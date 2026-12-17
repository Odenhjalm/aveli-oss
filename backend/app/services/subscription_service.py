from __future__ import annotations

import hashlib
import json
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Literal, Mapping, TypeGuard, TypedDict
from uuid import UUID, uuid4

from .. import stripe_client_facade as stripe
from psycopg import errors as database_errors
from starlette.concurrency import run_in_threadpool

from .. import stripe_account_guard, stripe_mode
from ..config import settings
from . import meta_capi_service
from . import membership_billing_registry_service as billing_registry
from ..db import pool
from ..repositories import checkout_attempts as checkout_attempts_repo
from ..repositories import memberships as memberships_repo
from ..repositories import membership_support as membership_support_repo
from ..repositories import membership_tier_elections as membership_tier_elections_repo
from ..repositories import orders as orders_repo
from ..repositories import payments as payments_repo
from ..repositories import stripe_customers as stripe_customers_repo
from ..schemas.billing import (
    OnboardingCheckoutLaunchData,
    OnboardingCheckoutRecoveryAction,
    OnboardingCheckoutStateResponse,
    ResolveCheckoutSessionResponse,
    SubscriptionCheckoutResponse,
    SubscriptionInterval,
)
from ..services.onboarding_state import sync_onboarding_state
from . import acquisition_intent_service, notification_service, payment_settlement
from . import membership_past_due_release, membership_payment_notice_service
from . import welcome_email_service
from .checkout_order_idempotency import (
    checkout_order_idempotency_key_hash,
    derive_checkout_order_idempotency_key,
)
from ..utils import membership_status
from .membership_access import membership_tier_from_row
from . import checkout_commercial_semantics as commercial

logger = logging.getLogger(__name__)

RETURN_PATH = "#/checkout/return?session_id={CHECKOUT_SESSION_ID}"
REACTIVATION_EXTENSION_DAYS = 30
MEMBERSHIP_FLOW_REACTIVATION = "reactivation"
MEMBERSHIP_FLOW_SPECIAL_OFFER_ACQUISITION = "special_offer_acquisition"
CHECKOUT_RESOLUTION_RETRY_AFTER_MS = 1500
ORDINARY_MEMBERSHIP_PRODUCT_KEY = "ordinary_membership"
ORDINARY_MEMBERSHIP_RUNTIME_CHANNEL = "ordinary_self_signup"
OPEN_CHECKOUT_ATTEMPT_STATES = frozenset({"open"})
BLOCKING_CHECKOUT_ATTEMPT_STATES = frozenset(
    {"creating", "creation_unknown", "settlement_pending", "operator_review"}
)
RESTARTABLE_CHECKOUT_ATTEMPT_STATES = frozenset(
    {"expired", "canceled", "superseded", "create_failed"}
)
WAIT_CHECKOUT_ATTEMPT_STATES = frozenset({"creating", "settlement_pending"})
SUPPORT_CHECKOUT_ATTEMPT_STATES = frozenset({"creation_unknown", "operator_review"})
# M-010 b: a settled purchase whose subscription is not shown to have ended.
_GM7_SETTLED_PURCHASE_SUPPORT_REASON = "paid_applied_without_active_membership"
_GM7_SETTLED_PURCHASE_UNPROVEN_REFUSAL = "settled_purchase_subscription_not_shown_ended"
LOG_EVENT_SETTLED_SUBSCRIPTION_ENDED = "MEMBERSHIP_SETTLED_SUBSCRIPTION_ENDED_BY_STRIPE"
LOG_EVENT_SETTLED_SUBSCRIPTION_CHECK_FAILED = "MEMBERSHIP_SETTLED_SUBSCRIPTION_STRIPE_CHECK_FAILED"
STRIPE_CANCEL_INTENT_LOCAL_STATUSES = frozenset({"active", "past_due", "canceled"})
# The expiry paths write terminal evidence in the Phase 5D form straight from
# Stripe's expired checkout session. A retained expiration event can also
# establish the same state during reconciliation.
EXPIRED_CHECKOUT_SESSION_EVIDENCE_PROVENANCE = "stripe_checkout_session_expired_v1"


@dataclass(frozen=True)
class MembershipSubscriptionResolution:
    membership: Mapping[str, Any]
    subscription_id: str


class SubscriptionError(Exception):
    status_code = 400

    def __init__(self, detail: str, status_code: int | None = None) -> None:
        super().__init__(detail)
        if status_code is not None:
            self.status_code = status_code
        self.detail = detail


class SubscriptionConfigError(SubscriptionError):
    def __init__(self, detail: str) -> None:
        super().__init__(detail, status_code=503)


MEMBERSHIP_PAYMENT_PAST_DUE_ERROR_CODE = "membership_payment_past_due"
MEMBERSHIP_PAYMENT_PAST_DUE_MESSAGE = (
    "Den senaste betalningen för ditt medlemskap gick inte igenom, så du behöver "
    "inte teckna ett nytt. Betala den obetalda fakturan via länken i mejlet om "
    "betalningen, så fortsätter medlemskapet. Hittar du inte mejlet kan du skriva "
    "till support@example.invalid."
)


class MembershipPaymentPastDueError(SubscriptionError):

    error_code = MEMBERSHIP_PAYMENT_PAST_DUE_ERROR_CODE

    def __init__(self) -> None:
        super().__init__(MEMBERSHIP_PAYMENT_PAST_DUE_MESSAGE, status_code=409)


def _refuse_unsettled_past_due_membership(
    membership: Mapping[str, Any] | None,
    *,
    released_subscription_id: str | None = None,
) -> None:
    """Evaluate the restriction locally from the row and a prior Stripe response."""
    if membership_past_due_release.still_owed(
        membership, released_subscription_id=released_subscription_id
    ):
        raise MembershipPaymentPastDueError()


async def _refuse_owed_past_due_membership(
    membership: Mapping[str, Any] | None,
) -> str | None:
    """Block checkout while Stripe is collecting payment on an existing subscription."""
    released = await membership_past_due_release.released_past_due_subscription_id(
        membership
    )
    _refuse_unsettled_past_due_membership(membership, released_subscription_id=released)
    return released


async def get_onboarding_checkout_state(
    user: Mapping[str, Any], interval: SubscriptionInterval,
) -> OnboardingCheckoutStateResponse:
    user_id = str(UUID(str(user["id"])))
    email = _normalized_checkout_email(user)
    # Read Stripe before the transaction as in create_subscription_checkout.
    released_past_due_subscription_id = await _refuse_owed_past_due_membership(
        await memberships_repo.get_membership(user_id)
    )
    state, unproven_settled_subscription_id = await _read_onboarding_checkout_state(
        user_id,
        email,
        interval,
        released_past_due_subscription_id=released_past_due_subscription_id,
        ended_settled_subscription_id=None,
    )
    if unproven_settled_subscription_id is None:
        return state
    # Her last purchase settled, but neither the row nor anything read so far
    # shows that its subscription has ended. One read at Stripe, with no
    # connection held, then the same read-only look again.
    ended_settled_subscription_id = await _gm7_read_ended_settled_subscription(
        unproven_settled_subscription_id
    )
    if ended_settled_subscription_id is None:
        return state
    state, _ = await _read_onboarding_checkout_state(
        user_id,
        email,
        interval,
        released_past_due_subscription_id=released_past_due_subscription_id,
        ended_settled_subscription_id=ended_settled_subscription_id,
    )
    return state


async def _read_onboarding_checkout_state(
    user_id: str,
    email: str,
    interval: SubscriptionInterval,
    *,
    released_past_due_subscription_id: str | None,
    ended_settled_subscription_id: str | None,
) -> tuple[OnboardingCheckoutStateResponse, str | None]:
    """The read-only answer, and a settled subscription only Stripe can show ended.

    The second value is set only when the answer is the M-010 b support answer
    and one read at Stripe could still show that the subscription of her last
    settled purchase has ended. Nothing here reads Stripe.
    """
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            membership = await memberships_repo.get_membership(user_id, conn=conn)
            _refuse_unsettled_past_due_membership(
                membership, released_subscription_id=released_past_due_subscription_id
            )
            if membership_tier_from_row(membership) == "paid":
                return _onboarding_checkout_none("active_membership", entry_state_refresh_required=True), None
            snapshot = await checkout_attempts_repo.get_ordinary_purchase_snapshot(
                user_id, conn=conn, for_update=False,
            )
            try:
                provider_mode = stripe_mode.resolve_stripe_context().mode.value
            except stripe_mode.StripeConfigurationError:
                provider_mode = None
            await _gm7_load_terminal_evidence(
                snapshot, user_id=user_id, email=email, provider_mode=provider_mode, conn=conn,
            )
            blocker = _gm7_snapshot_blocker(snapshot)
            if blocker:
                return _onboarding_checkout_support(blocker), None
            attempts = snapshot.get("attempts") or []
            if not attempts:
                return _onboarding_checkout_none("no_checkout_attempt"), None
            active = [a for a in attempts if a.get("state") in checkout_attempts_repo.ACTIVE_COMPATIBLE_STATES]
            attempt = active[0] if active else max(attempts, key=lambda a: str(a.get("created_at") or a["id"]))
            seen = set()
            while attempt.get("state") == "superseded":
                if str(attempt["id"]) in seen:
                    return _onboarding_checkout_support("checkout_successor_cycle"), None
                seen.add(str(attempt["id"]))
                successor = next(
                    (a for a in attempts if str(a["id"]) == str(attempt.get("superseded_by_attempt_id"))), None
                )
                if successor is None:
                    return _onboarding_checkout_support("checkout_successor_missing"), None
                attempt = successor
            requested = None
            try:
                context = stripe_mode.resolve_stripe_context()
                price_config = stripe_mode.resolve_membership_price(interval, context)
                requested = _gm7_requested_terms(
                    membership,
                    interval,
                    context,
                    price_config,
                    released_past_due_subscription_id=released_past_due_subscription_id,
                )
            except stripe_mode.StripeConfigurationError:
                pass
            # A concluded purchase is explained only when the row that followed
            # it exists, no longer holds paid access, and the subscription the
            # purchase created is shown to have ended: by that same Stripe row,
            # or by Stripe itself. A free row or a grant carries no such proof.
            explained = False
            unproven_settled_subscription_id = None
            if attempt.get("state") == "paid_applied" and (
                membership is not None
                and _gm7_may_request_ordinary_purchase(
                    membership,
                    released_past_due_subscription_id=released_past_due_subscription_id,
                )
            ):
                explained, unproven_settled_subscription_id = _gm7_settled_subscription_proof(
                    snapshot,
                    attempt,
                    membership,
                    released_past_due_subscription_id=released_past_due_subscription_id,
                    ended_settled_subscription_id=ended_settled_subscription_id,
                )
            response = await _project_onboarding_checkout_attempt(
                attempt,
                expected_user_id=user_id,
                expected_email=email,
                requested=requested,
                snapshot=snapshot,
                conn=conn,
                concluded_purchase_explained=explained,
            )
            if response.reason != _GM7_SETTLED_PURCHASE_SUPPORT_REASON:
                unproven_settled_subscription_id = None
            return response, unproven_settled_subscription_id


def is_membership_checkout_session(payload: Mapping[str, Any]) -> bool:
    metadata = payload.get("metadata")
    checkout_type = None
    if isinstance(metadata, Mapping):
        checkout_type = metadata.get("checkout_type")
    normalized_checkout_type = str(checkout_type or "").strip().lower()
    if normalized_checkout_type in {
        "membership",
        "membership_reactivation",
    }:
        return True
    if normalized_checkout_type:
        return False
    return str(payload.get("mode") or "").strip().lower() == "subscription"


def is_membership_event_type(event_type: str | None) -> bool:
    return str(event_type or "") in {
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
        "checkout.session.expired",
        "customer.subscription.created",
        "customer.subscription.updated",
        "customer.subscription.deleted",
        # Stripe delivers ``invoice.paid`` for recurring settlements; the legacy
        # ``invoice.payment_succeeded`` name is kept so older webhook
        # configurations keep routing to the same handler.
        "invoice.paid",
        "invoice.payment_succeeded",
        "invoice.payment_failed",
        "invoice_payment.paid",
    }


_SWEDISH_MONTHS = (
    "januari",
    "februari",
    "mars",
    "april",
    "maj",
    "juni",
    "juli",
    "augusti",
    "september",
    "oktober",
    "november",
    "december",
)


def _swedish_date(value: datetime) -> str:
    return f"{value.day} {_SWEDISH_MONTHS[value.month - 1]} {value.year}"


def _is_protected_granted_membership(membership: Mapping[str, Any] | None) -> bool:
    if not membership_status.is_membership_row_active(membership):
        return False
    row = membership or {}
    source = str(row.get("source") or "").strip().lower()
    return source in {"invitation", "teacher_manual_grant"} or (
        source in {"coupon", "referral"} and not _as_string(row.get("provider_subscription_id"))
    )


class _OrdinarySubscriptionData(TypedDict):
    metadata: dict[str, str]


async def _require_no_active_membership_subscription(user_id: str) -> str | None:
    """Refuse a duplicate membership purchase with a description of the current membership."""
    membership = await memberships_repo.get_membership(user_id)
    if membership_tier_from_row(membership) == "free":
        return "free"
    if not membership_status.is_membership_row_active(membership):
        return None
    expires_at = _to_datetime((membership or {}).get("expires_at"))
    if expires_at is not None:
        raise SubscriptionError(
            "Du har redan ett aktivt medlemskap till och med "
            f"{_swedish_date(expires_at)}. Ett konto kan bara ha en "
            "medlemskapsprenumeration i taget — säg upp den befintliga först om "
            "du vill byta.",
            status_code=409,
        )
    raise SubscriptionError(
        "Du har redan ett aktivt medlemskap. Ett konto kan bara ha en "
        "medlemskapsprenumeration i taget — säg upp den befintliga först om du "
        "vill byta.",
        status_code=409,
    )


async def create_subscription_checkout(
    user: Mapping[str, Any],
    interval: SubscriptionInterval,
    *,
    acquisition_intent_id: str | None = None,
    acquisition_intent_token: str | None = None,
) -> SubscriptionCheckoutResponse:
    user_id = str(UUID(str(user["id"])))
    email = _normalized_checkout_email(user)
    prepared = await acquisition_intent_service.prepare_membership_checkout(
        user=user,
        intent_id=acquisition_intent_id,
        intent_token=acquisition_intent_token,
    )
    membership = await memberships_repo.get_membership(user_id)
    released_past_due_subscription_id = await _refuse_owed_past_due_membership(membership)
    if membership_tier_from_row(membership) == "paid":
        await _require_no_active_membership_subscription(user_id)
    try:
        context = stripe_mode.resolve_stripe_context()
        price_config = stripe_mode.resolve_membership_price(interval, context)
    except stripe_mode.StripeConfigurationError as exc:
        raise SubscriptionConfigError(str(exc)) from exc
    attempt_id = str(uuid4())
    key = derive_checkout_attempt_idempotency_key(
        attempt_id=attempt_id,
        user_id=user_id,
        email=email,
        product_key=ORDINARY_MEMBERSHIP_PRODUCT_KEY,
        interval=interval.value,
        runtime_channel=ORDINARY_MEMBERSHIP_RUNTIME_CHANNEL,
        stripe_mode=context.mode.value,
    )
    key_hash = _checkout_attempt_idempotency_key_hash(key)
    initial_metadata = {
        "checkout_type": "membership",
        "source": "purchase",
        "idempotency_key_authority": "checkout_attempt",
        "idempotency_key_hash": key_hash,
        "stripe_mode": context.mode.value,
        "price_id": price_config.price_id,
        "product_key": ORDINARY_MEMBERSHIP_PRODUCT_KEY,
        "runtime_channel": ORDINARY_MEMBERSHIP_RUNTIME_CHANNEL,
        "gm7_request_id": attempt_id,
    }
    if prepared is not None:
        initial_metadata.update(prepared.metadata)

    async def _admit_under_lock(
        ended_settled_subscription_id: str | None,
    ) -> tuple[Any, Any, str | None, str | None]:
        """The first locked look: reuse, refuse, or reserve a new attempt.

        Also returns the settled subscription one read at Stripe could still
        show ended. The read is made by the caller, after the lock is gone.
        """
        reuse = None
        refusal = None
        unproven_settled_subscription_id = None
        async with membership_support_repo.membership_grant_transaction(user_id) as conn:
            membership = await memberships_repo.get_membership(user_id, conn=conn)
            _refuse_unsettled_past_due_membership(
                membership, released_subscription_id=released_past_due_subscription_id
            )
            snapshot = await checkout_attempts_repo.get_ordinary_purchase_snapshot(user_id, conn=conn, for_update=True)
            await _gm7_load_terminal_evidence(
                snapshot,
                user_id=user_id,
                email=email,
                provider_mode=context.mode.value,
                conn=conn,
            )
            candidate, refusal = _gm7_purchase_candidate(snapshot)
            requested = _gm7_requested_terms(
                membership,
                interval,
                context,
                price_config,
                released_past_due_subscription_id=released_past_due_subscription_id,
            )
            # A new purchase never starts while the subscription her last
            # settled purchase created may still renew (M-010 b): a free row or
            # an ended grant after it says nothing about that subscription.
            # This asks only for a row that may buy; a row a live subscription
            # stands behind is refused by its unknown terms, and a subject with
            # no row at all is unchanged.
            settled = (
                _gm7_latest_settled_attempt(snapshot)
                if membership is not None
                and _gm7_may_request_ordinary_purchase(
                    membership,
                    released_past_due_subscription_id=released_past_due_subscription_id,
                )
                else None
            )
            settled_shown_ended, unproven_settled_subscription_id = (
                (True, None)
                if settled is None
                else _gm7_settled_subscription_proof(
                    snapshot,
                    settled,
                    membership,
                    released_past_due_subscription_id=released_past_due_subscription_id,
                    ended_settled_subscription_id=ended_settled_subscription_id,
                )
            )
            if refusal is None and candidate is not None:
                reuse, refusal = await _gm7_admit_reuse(
                    candidate,
                    snapshot=snapshot,
                    membership=membership,
                    requested=requested,
                    user_id=user_id,
                    email=email,
                    conn=conn,
                )
            elif refusal is None:
                if membership_tier_from_row(membership) == "paid":
                    refusal = "active_membership"
                elif settled is not None and not settled_shown_ended:
                    refusal = _GM7_SETTLED_PURCHASE_UNPROVEN_REFUSAL
                else:
                    # Reserve before customer/session work. A competing month/year
                    # request observes this committed creating row, including when
                    # no membership row existed when the advisory lock was taken.
                    try:
                        async with conn.transaction():
                            await _gm7_reserve_terminal_successor(
                                snapshot=snapshot,
                                attempt_id=attempt_id,
                                user_id=user_id,
                                email=email,
                                product_key=ORDINARY_MEMBERSHIP_PRODUCT_KEY,
                                interval=interval.value,
                                runtime_channel=ORDINARY_MEMBERSHIP_RUNTIME_CHANNEL,
                                stripe_customer_id=None,
                                provider_idempotency_key_hash=key_hash,
                                metadata=initial_metadata,
                                conn=conn,
                            )
                    except checkout_attempts_repo.CheckoutAttemptConflict:
                        snapshot = await checkout_attempts_repo.get_ordinary_purchase_snapshot(
                            user_id, conn=conn, for_update=True
                        )
                        await _gm7_load_terminal_evidence(
                            snapshot,
                            user_id=user_id,
                            email=email,
                            provider_mode=context.mode.value,
                            conn=conn,
                        )
                        candidate, refusal = _gm7_purchase_candidate(snapshot)
                        if candidate is not None and refusal is None:
                            reuse, refusal = await _gm7_admit_reuse(
                                candidate,
                                snapshot=snapshot,
                                membership=membership,
                                requested=requested,
                                user_id=user_id,
                                email=email,
                                conn=conn,
                            )
                        else:
                            refusal = refusal or "checkout_conflict_unresolved"
            if refusal is None:
                # A retained provider expiry may have been learned before the
                # registry existed, or after a crash between the two writes.
                for prior in snapshot.get('attempts',[]):
                    proof=_gm7_terminal_proof(snapshot,prior)
                    if proof is not None:
                        await billing_registry.release_expired_session(user_id=user_id,reservation_id=str(prior['id']),
                            session={'id':proof.session_id,'customer':proof.customer_id,'status':'expired',
                                     'subscription':None,'payment_status':'unpaid'},conn=conn)
                try:
                    await billing_registry.reserve_start(
                        user_id=user_id, provider='stripe', provider_environment=context.mode.value,
                        reservation_id=str(candidate['id']) if reuse is not None else attempt_id,
                        conn=conn, verified_ended_subscription_id=ended_settled_subscription_id or released_past_due_subscription_id,
                    )
                except billing_registry.BillingRelationError as exc:
                    raise SubscriptionError(exc.message,status_code=409) from exc
        return candidate, reuse, refusal, unproven_settled_subscription_id

    # Identity is proved before reserving a checkout attempt, outside its DB lock.
    await run_in_threadpool(stripe_account_guard.ensure_expected_account, context)
    await _reconcile_billing_inventory_before_start(user_id,context)
    candidate, reuse, refusal, unproven_settled_subscription_id = await _admit_under_lock(None)
    if refusal == _GM7_SETTLED_PURCHASE_UNPROVEN_REFUSAL and unproven_settled_subscription_id:
        # No lock is held here (J7: Stripe is never read under the subject's
        # lock). Nothing was reserved, so the locked look simply runs again.
        ended_settled_subscription_id = await _gm7_read_ended_settled_subscription(
            unproven_settled_subscription_id
        )
        if ended_settled_subscription_id is not None:
            candidate, reuse, refusal, _ = await _admit_under_lock(ended_settled_subscription_id)
    if refusal:
        raise SubscriptionError(_gm7_refusal_message(refusal), status_code=409)
    if reuse is not None:
        await acquisition_intent_service.mark_checkout_started(
            prepared=prepared,
            user=user,
            checkout_attempt_id=candidate["id"],
            order_id=reuse.order_id,
        )
        return reuse

    request_api_version = commercial.ORDINARY_CHECKOUT_STRIPE_REQUEST_API_VERSION
    try:
        price = await stripe_mode.ensure_price_accessible(price_config, context)
        customer_id = await _get_or_create_customer(user)
    except stripe_mode.StripeConfigurationError as exc:
        await _gm7_creation_failure(user_id, attempt_id, "provider_price_unavailable", rejected=True)
        raise SubscriptionConfigError(str(exc)) from exc
    except Exception:
        await _gm7_creation_failure(user_id, attempt_id, "creation_preparation_unknown")
        raise
    amount_cents, currency = _extract_amount_and_currency(price)
    metadata = {
        "checkout_type": "membership",
        "source": "purchase",
        "user_id": user_id,
        "interval": interval.value,
        "price_id": price_config.price_id,
        "checkout_attempt_id": attempt_id,
        "product_key": ORDINARY_MEMBERSHIP_PRODUCT_KEY,
        "runtime_channel": ORDINARY_MEMBERSHIP_RUNTIME_CHANNEL,
    }
    if prepared is not None:
        metadata.update(prepared.metadata)
    async with membership_support_repo.membership_grant_transaction(user_id) as conn:
        current = await checkout_attempts_repo.get_attempt_by_id(attempt_id, conn=conn)
        membership = await memberships_repo.get_membership(user_id, conn=conn)
        snapshot = await checkout_attempts_repo.get_ordinary_purchase_snapshot(user_id, conn=conn, for_update=True)
        await _gm7_load_terminal_evidence(
            snapshot, user_id=user_id, email=email, provider_mode=context.mode.value, conn=conn
        )
        if (
            not _gm7_owns_creation(current, attempt_id)
            or _gm7_snapshot_blocker(snapshot)
            or membership_tier_from_row(membership) == "paid"
            or membership_past_due_release.still_owed(
                membership,
                released_subscription_id=released_past_due_subscription_id,
            )
        ):
            raise SubscriptionError("Checkoutförsöket kräver manuell kontroll", status_code=409)
        if (
            str(current.get("id")) != attempt_id
            or str(current.get("user_id")) != user_id
            or current.get("provider_idempotency_key_hash") != key_hash
            or current.get("order_id") is not None
            or any(
                name in current["metadata"]
                for name in (
                    "gm7_creation_request",
                    "gm7_creation_confirmation",
                )
            )
        ):
            raise SubscriptionError("Checkoutförsöket kräver manuell kontroll", status_code=409)
        order = await orders_repo.create_order(
            user_id=user_id,
            course_id=None,
            bundle_id=None,
            amount_cents=amount_cents,
            currency=currency,
            order_type="subscription",
            metadata=metadata,
            stripe_customer_id=customer_id,
            stripe_subscription_id=None,
            conn=conn,
        )
        metadata["order_id"] = str(order["id"])
        # Every ordinary purchase pays immediately: a new signup, a free
        # upgrade and a former member alike. Reactivation is its own path.
        subscription_data: _OrdinarySubscriptionData = {"metadata": metadata}
        # Separate persisted copies from the immutable context used by the POST.
        request_snapshot = json.dumps(
            _gm7_creation_request(
                user_id=user_id,
                attempt_id=attempt_id,
                order_id=str(order["id"]),
                customer_id=customer_id,
                key_hash=key_hash,
                context=context,
                price=price,
                interval=interval,
                subscription_data=subscription_data,
                stripe_request_api_version=request_api_version,
                requested_price_id=price_config.price_id,
            ),
            sort_keys=True,
            separators=(",", ":"),
        )
        attached = await checkout_attempts_repo.attach_order(
            attempt_id=attempt_id,
            order_id=order["id"],
            metadata={
                "order_id": str(order["id"]),
                "amount_cents": amount_cents,
                "currency": currency,
                "gm7_creation_request": json.loads(request_snapshot),
            },
            conn=conn,
        )
        if attached is None:
            raise SubscriptionError("Checkoutförsöket kunde inte kopplas till ordern", status_code=502)
        if (
            not _gm7_owns_creation(attached, attempt_id)
            or "gm7_creation_confirmation" in attached["metadata"]
            or not _gm7_creation_request_matches(attached, request_snapshot)
        ):
            raise SubscriptionError("Checkoutförsöket kräver manuell kontroll", status_code=409)
    await acquisition_intent_service.mark_checkout_started(
        prepared=prepared,
        user=user,
        checkout_attempt_id=attempt_id,
        order_id=order["id"],
    )
    return_url = _build_frontend_url(RETURN_PATH)

    def _create_session() -> dict[str, Any]:
        return stripe_account_guard.call(
            context,
            stripe.checkout.Session.create,
            **json.loads(request_snapshot)["accepted_parameters"],
            return_url=return_url,
            locale="sv",
            metadata=metadata,
            idempotency_key=key,
            stripe_version=json.loads(request_snapshot)["stripe_request_api_version"],
        )

    try:
        session = _plain_mapping(await run_in_threadpool(_create_session))
    except stripe.error.InvalidRequestError as exc:  # type: ignore[attr-defined]
        await _gm7_creation_failure(
            user_id,
            attempt_id,
            _stripe_checkout_create_error_code(exc),
            rejected=True,
            error_type=exc.__class__.__name__,
        )
        if getattr(exc, "code", "") == "resource_missing":
            raise SubscriptionConfigError(_price_missing_message(price_config, context)) from exc
        raise SubscriptionError(_format_invalid_request(exc), status_code=502) from exc
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        await _gm7_creation_failure(
            user_id, attempt_id, _stripe_checkout_create_error_code(exc), error_type=exc.__class__.__name__
        )
        raise SubscriptionError("Stripe-fel vid prenumerationssession", status_code=502) from exc
    session_id = _as_string(session.get("id"))
    client_secret = _as_string(session.get("client_secret"))
    confirmation = _gm7_creation_confirmation(json.loads(request_snapshot), session)
    try:
        expires_at = _to_datetime(session["expires_at"]) if type(session.get("expires_at")) is int else None
    except (ValueError, OverflowError, OSError):
        expires_at = None
    if not session_id or not client_secret or expires_at is None:
        code = (
            "stripe_session_missing_id"
            if not session_id
            else "stripe_session_missing_client_secret"
            if not client_secret
            else "stripe_session_missing_expires_at"
        )
        await _gm7_creation_failure(
            user_id,
            attempt_id,
            code,
            provider_observation={
                "observation_id": f"creation-incomplete:{attempt_id}",
                "session_id": session_id,
                "provenance": "provider_creation_response",
                "creation_confirmation": confirmation,
            },
        )
        raise SubscriptionError("Stripe-session saknar bekräftade uppgifter", status_code=502)
    response_metadata = session.get("metadata") or {}
    conflicting_binding = (
        (session.get("customer") is not None and _stripe_reference_id(session["customer"]) != customer_id)
        or (session.get("mode") is not None and session["mode"] != "subscription")
        or (session.get("livemode") is not None and session["livemode"] is not (context.mode.value == "live"))
        or not isinstance(response_metadata, Mapping)
        or any(
            response_metadata.get(k) is not None and response_metadata[k] != metadata[k]
            for k in ("user_id", "order_id", "checkout_attempt_id")
        )
    )
    if conflicting_binding:
        await _gm7_creation_failure(
            user_id,
            attempt_id,
            "provider_creation_identity_mismatch",
            provider_observation={
                "observation_id": f"creation-binding:{session_id}",
                "session_id": session_id,
                "customer_id": session.get("customer"),
                "mode": session.get("mode"),
                "recorded_at": datetime.now(timezone.utc).isoformat(),
                "provenance": "provider_creation_response",
                "creation_confirmation": confirmation,
            },
        )
        raise SubscriptionError("Checkoutförsöket kräver manuell kontroll", status_code=409)
    refusal = None
    launch = None
    try:
        async with membership_support_repo.membership_grant_transaction(user_id) as conn:
            membership = await memberships_repo.get_membership(user_id, conn=conn)
            snapshot = await checkout_attempts_repo.get_ordinary_purchase_snapshot(user_id, conn=conn, for_update=True)
            await _gm7_load_terminal_evidence(
                snapshot, user_id=user_id, email=email, provider_mode=context.mode.value, conn=conn
            )
            current = next((row for row in snapshot["attempts"] if str(row["id"]) == attempt_id), None)
            current_order = _gm7_order(snapshot, current) if current is not None else None
            owned = bool(
                _gm7_owns_creation(current, attempt_id)
                and _gm7_creation_request_matches(current, request_snapshot)
                and "gm7_creation_confirmation" not in current["metadata"]
                and current_order
                and str(current_order["user_id"]) == user_id
                and str(current_order["id"]) == str(order["id"])
                and current_order.get("status") == "pending"
                and current_order.get("stripe_checkout_id") in (None, session_id)
                and current_order.get("stripe_customer_id") == customer_id
                and not any(
                    current_order.get(k)
                    for k in ("stripe_subscription_id", "stripe_payment_intent", "provider_payment_reference")
                )
            )
            creation_patch = {
                "stripe_checkout_id": session_id,
                "stripe_customer_id": customer_id,
                "gm7_creation_confirmation": confirmation,
            }
            if not owned:
                observation = {
                    "observation_id": f"creation-return:{session_id}",
                    "session_id": session_id,
                    "recorded_at": datetime.now(timezone.utc).isoformat(),
                    "provenance": "late_creation_response",
                    "creation_confirmation": confirmation,
                }
                if current:
                    patch = {
                        "gm7_reconciliation_required": True,
                        "gm7_provider_observations": {"version": 1, "items": [observation]},
                    }
                    if _is_protected_granted_membership(membership) and current.get("state") in {"creating", "open"}:
                        await checkout_attempts_repo.transition_ordinary_attempt(
                            attempt_id=attempt_id,
                            expected_states=(current["state"],),
                            state="operator_review",
                            recovery_action="contact_support",
                            operator_review_reason="active_membership",
                            metadata_patch=patch,
                            conn=conn,
                        )
                    else:
                        await checkout_attempts_repo.append_ordinary_attempt_evidence(
                            attempt_id=attempt_id,
                            metadata_patch=patch,
                            conn=conn,
                        )
                else:
                    await membership_support_repo.insert_billing_log(
                        user_id=user_id,
                        step="gm7_unbound_creation_return",
                        info=observation,
                        conn=conn,
                    )
                refusal = "checkout_creation_ownership_changed"
            else:
                await orders_repo.set_order_checkout_reference(
                    order_id=order["id"],
                    checkout_id=session_id,
                    payment_intent=_stripe_reference_id(session.get("payment_intent")),
                    subscription_id=_stripe_reference_id(session.get("subscription")),
                    customer_id=customer_id,
                    conn=conn,
                )
                if membership_tier_from_row(membership) == "paid":
                    # Preserve the creation even when a grant won the race. An
                    # attempted open write would invoke the protected-grant guard.
                    await checkout_attempts_repo.transition_ordinary_attempt(
                        attempt_id=attempt_id,
                        expected_states=("creating",),
                        state="operator_review",
                        recovery_action="contact_support",
                        operator_review_reason="active_membership",
                        metadata_patch=creation_patch,
                        conn=conn,
                    )
                else:
                    opened = await checkout_attempts_repo.mark_attempt_open(
                        attempt_id=attempt_id,
                        stripe_checkout_id=session_id,
                        stripe_customer_id=customer_id,
                        expires_at=expires_at,
                        provider_created_at=_to_datetime(confirmation.get("provider_created_at")),
                        metadata={**creation_patch, "stripe_client_secret": client_secret},
                        conn=conn,
                        expected_states=("creating",),
                        expected_request_id=attempt_id,
                    )
                    if opened is None:
                        raise SubscriptionError("Checkoutförsöket kunde inte öppnas", status_code=502)
                # Re-read after evidence persistence. The existing order/attempt
                # writes already acquired identity locks in the established order.
                membership = await memberships_repo.get_membership(user_id, conn=conn)
                election = await membership_tier_elections_repo.read_election(user_id, conn=conn)
                subject = await membership_support_repo.get_checkout_subject_identity(user_id, conn=conn)
                snapshot = await checkout_attempts_repo.get_ordinary_purchase_snapshot(
                    user_id, conn=conn, for_update=True
                )
                await _gm7_load_terminal_evidence(
                    snapshot, user_id=user_id, email=email, provider_mode=context.mode.value, conn=conn
                )
                current = next((row for row in snapshot["attempts"] if str(row["id"]) == attempt_id), None)
                current_order = _gm7_order(snapshot, current) if current is not None else None
                intent_id = metadata.get("acquisition_intent_id")
                intent = (
                    await membership_support_repo.get_checkout_acquisition_context(intent_id, conn=conn)
                    if intent_id
                    else None
                )
                refusal = _gm7_final_creation_context_refusal(
                    current=current,
                    order=current_order,
                    subject=subject,
                    election=election,
                    intent_id=intent_id,
                    intent=intent,
                    user_id=user_id,
                    email=email,
                    attempt_id=attempt_id,
                    session=session,
                    confirmation=confirmation,
                    request_snapshot=request_snapshot,
                ) or _gm7_snapshot_blocker(snapshot)
                if refusal is None:
                    requested = _gm7_requested_terms(
                        membership,
                        interval,
                        context,
                        price_config,
                        released_past_due_subscription_id=released_past_due_subscription_id,
                    )
                    launch, refusal = await _gm7_admit_reuse(
                        current,
                        snapshot=snapshot,
                        membership=membership,
                        requested=requested,
                        user_id=user_id,
                        email=email,
                        conn=conn,
                    )
                if refusal and current and current.get("state") == "open":
                    latest = await checkout_attempts_repo.get_attempt_by_id(attempt_id, conn=conn)
                    if latest and latest.get("state") == "open":
                        await checkout_attempts_repo.transition_ordinary_attempt(
                            attempt_id=attempt_id,
                            expected_states=("open",),
                            state="operator_review",
                            recovery_action="contact_support",
                            operator_review_reason=refusal,
                            metadata_patch={"gm7_final_admission_refusal": refusal},
                            conn=conn,
                        )
                if launch is not None and refusal is None:
                    await membership_support_repo.insert_billing_log(
                        user_id=user_id,
                        step="create_subscription_session",
                        info={
                            "interval": interval.value,
                            "price_id": price_config.price_id,
                            "session_id": session_id,
                            "order_id": str(order["id"]),
                            "checkout_attempt_id": attempt_id,
                        },
                        conn=conn,
                    )
    except database_errors.RaiseException as exc:
        if exc.diag.message_primary != "checkout_active_granted_membership":
            raise
        await _gm7_creation_failure(
            user_id,
            attempt_id,
            "active_granted_membership_before_checkout_launch",
            provider_observation={
                "observation_id": f"creation-grant:{session_id}",
                "session_id": session_id,
                "provenance": "provider_creation_response",
                "creation_confirmation": confirmation,
            },
        )
        raise SubscriptionError(
            "Ditt medlemskap är redan ordnat. Fortsätt till appen utan att betala.", status_code=409
        ) from exc
    if refusal:
        raise SubscriptionError(_gm7_refusal_message(refusal), status_code=409)
    if launch is None:
        raise SubscriptionError("Checkoutförsöket kräver manuell kontroll", status_code=409)
    return launch


def _gm7_final_creation_context_refusal(
    *,
    current,
    order,
    subject,
    election,
    intent_id,
    intent,
    user_id,
    email,
    attempt_id,
    session,
    confirmation,
    request_snapshot,
):
    if (
        not subject
        or str(subject.get("user_id")) != user_id
        or str(subject.get("email") or "").strip().lower() != email
        or subject.get("deletion_state") != "active"
        or (subject.get("auth_user_present") and str(subject.get("auth_user_email") or "").strip().lower() != email)
    ):
        return "checkout_subject_changed"
    if election not in (None, "free", "paid"):
        return "checkout_tier_election_unknown"
    if (
        not current
        or not order
        or current.get("state") != "open"
        or not _gm7_creation_request_matches(current, request_snapshot)
        or current["metadata"].get("gm7_creation_confirmation") != confirmation
        or current.get("stripe_checkout_id") != session.get("id")
        or str(current.get("user_id")) != user_id
        or str(order.get("user_id")) != user_id
        or current["metadata"].get("gm7_replacement")
        or current["metadata"].get("gm7_reconciliation_required")
    ):
        return "checkout_creation_ownership_changed"
    if (
        session.get("status") != "open"
        or session.get("payment_status") != "unpaid"
        or "subscription" not in session
        or session["subscription"] is not None
        or "payment_intent" not in session
        or session["payment_intent"] is not None
    ):
        return "checkout_creation_economic_state_unresolved"
    if intent_id:
        expiry = _to_datetime((intent or {}).get("expires_at"))
        if (
            not intent
            or str(intent.get("id")) != str(intent_id)
            or str(intent.get("user_id")) != user_id
            or intent.get("status") != "checkout_started"
            or expiry is None
            or expiry <= datetime.now(timezone.utc)
            or str(intent.get("checkout_attempt_id")) != attempt_id
            or str(intent.get("order_id")) != str(order["id"])
            or (order.get("metadata") or {}).get("acquisition_intent_id") != str(intent_id)
        ):
            return "checkout_purchase_intent_changed"
    return None


def _gm7_former_member(
    membership: Mapping[str, Any] | None,
    *,
    released_past_due_subscription_id: str | None = None,
) -> bool:
    if membership is None or membership_tier_from_row(membership) is not None:
        return False
    status = str(membership.get("status") or "").strip().lower()
    if status == "past_due":
        return membership_status.is_unsettled_past_due_subscription(
            membership
        ) and not membership_past_due_release.still_owed(
            membership, released_subscription_id=released_past_due_subscription_id
        )
    return not (status == "active" and _as_string(membership.get("provider_subscription_id")))


def _gm7_may_request_ordinary_purchase(
    membership: Mapping[str, Any] | None,
    *,
    released_past_due_subscription_id: str | None = None,
) -> bool:
    return (
        membership is None
        or membership_tier_from_row(membership) == "free"
        or _gm7_former_member(
            membership, released_past_due_subscription_id=released_past_due_subscription_id
        )
    )


def _gm7_requested_terms(
    membership, interval, context, price_config, *, released_past_due_subscription_id=None
):
    if not _gm7_may_request_ordinary_purchase(
        membership, released_past_due_subscription_id=released_past_due_subscription_id
    ):
        # A held paid membership, or a row a live subscription may still stand
        # behind, is no ordinary purchase. Reactivation is its own path.
        return None
    try:
        return commercial.ordinary_requested_terms(
            interval=interval.value,
            price_id=price_config.price_id,
            provider_mode=context.mode.value,
        )
    except (ValueError, AttributeError):
        return None


def _gm7_latest_settled_attempt(snapshot: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """Her latest settled ordinary purchase (`paid_applied`), chosen as the GET chooses."""
    settled = [a for a in snapshot.get("attempts") or [] if a.get("state") == "paid_applied"]
    return max(settled, key=lambda a: str(a.get("created_at") or a["id"])) if settled else None


def _gm7_settled_subscription_proof(
    snapshot: Mapping[str, Any],
    settled: Mapping[str, Any],
    membership: Mapping[str, Any] | None,
    *,
    released_past_due_subscription_id: str | None,
    ended_settled_subscription_id: str | None,
) -> tuple[bool, str | None]:
    order = _gm7_order(snapshot, settled)
    subscription_id = _as_string((order or {}).get("stripe_subscription_id")) or ""
    if not subscription_id.startswith("sub_"):
        return False, None
    if subscription_id == ended_settled_subscription_id:
        return True, None
    row = membership or {}
    if (
        str(row.get("source") or "").strip().lower() == "purchase"
        and str(row.get("provider") or "").strip().lower() in {"", "stripe"}
        and _as_string(row.get("provider_subscription_id")) == subscription_id
        and _gm7_former_member(
            membership, released_past_due_subscription_id=released_past_due_subscription_id
        )
    ):
        return True, None
    # One read at most: a read already made for another subscription stands.
    return False, (None if ended_settled_subscription_id else subscription_id)


async def _gm7_read_ended_settled_subscription(subscription_id: str) -> str | None:
    """One read at Stripe, outside every lock and transaction."""
    return await membership_past_due_release.ended_stripe_subscription_id(
        subscription_id,
        released_event=LOG_EVENT_SETTLED_SUBSCRIPTION_ENDED,
        failed_event=LOG_EVENT_SETTLED_SUBSCRIPTION_CHECK_FAILED,
    )


async def _reconcile_billing_inventory_before_start(user_id,context):
    async def read(customer_id):
        def fetch():
            page=stripe_account_guard.call(context,stripe.Subscription.list,customer=customer_id,status='all',limit=100)
            result=[]
            for sub in page.auto_paging_iter():
                result.append(dict(_plain_mapping(sub)))
                if len(result)>1000:
                    raise SubscriptionError('Betalmedlemskapet kräver manuell kontroll',status_code=409)
            return result
        return await run_in_threadpool(fetch)
    try:
        await billing_registry.reconcile_before_start(user_id=user_id,provider_environment=context.mode.value,read_subscriptions=read)
    except billing_registry.BillingRelationError as exc:
        raise SubscriptionError(exc.message,status_code=409) from exc


def _gm7_refusal_message(reason: str) -> str:
    if reason in {"creating", "settlement_pending"}:
        return "Checkoutförsöket behandlas redan"
    if reason == "active_membership":
        return "Ditt medlemskap är redan ordnat. Fortsätt till appen utan att betala."
    return "Checkoutförsöket kräver manuell kontroll"


def _gm7_snapshot_blocker(snapshot: Mapping[str, Any]) -> str | None:
    if snapshot.get("orphan_orders"):
        return "ordinary_checkout_order_requires_reconciliation"
    attempts = snapshot.get("attempts") or []
    if any((a.get("metadata") or {}).get("gm7_reconciliation_required") for a in attempts):
        return "checkout_payment_requires_reconciliation"
    if any(
        a.get("state") in {"creating", "open"} and (a.get("metadata") or {}).get("gm7_replacement") for a in attempts
    ):
        return "provider_operation_not_admitted"
    if sum(a.get("state") in checkout_attempts_repo.ACTIVE_COMPATIBLE_STATES for a in attempts) > 1:
        return "multiple_active_ordinary_checkouts"
    for attempt in attempts:
        state = attempt.get("state")
        if state in checkout_attempts_repo.ACTIVE_COMPATIBLE_STATES or state == "paid_applied":
            continue
        if state == "superseded":
            if not any(str(a["id"]) == str(attempt.get("superseded_by_attempt_id")) for a in attempts):
                return "checkout_successor_missing"
            # A terminal predecessor's payment cannot be hidden by a different
            # interval's active row, even before a GM7 event flag was written.
            order = _gm7_order(snapshot, attempt)
            if (
                not order
                or order.get("status") == "paid"
                or order.get("stripe_subscription_id")
                or order.get("stripe_payment_intent")
                or order.get("provider_payment_reference")
                or any(str(p.get("order_id")) == str(attempt.get("order_id")) for p in snapshot.get("payments", []))
            ):
                return "checkout_payment_requires_reconciliation"
            if (attempt.get("metadata") or {}).get("gm7_replacement"):
                if not _gm7_terminal_handoff_valid(snapshot, attempt):
                    return "provider_operation_not_admitted"
                continue
            if not _gm7_safe_restart(
                {**attempt, "state": "expired"},
                order,
                snapshot.get("payments", []),
            ):
                return "checkout_terminal_state_unverified"
            continue
        if not _gm7_safe_restart(
            attempt,
            _gm7_order(snapshot, attempt),
            snapshot.get("payments", []),
            terminal_evidence=_gm7_terminal_proof(snapshot, attempt),
        ):
            return "checkout_terminal_state_unverified"
    return None


def _gm7_order(snapshot: Mapping[str, Any], attempt: Mapping[str, Any]):
    return next((o for o in snapshot.get("orders", []) if str(o["id"]) == str(attempt.get("order_id"))), None)


def _gm7_purchase_candidate(snapshot: Mapping[str, Any]):
    error = _gm7_snapshot_blocker(snapshot)
    if error:
        return None, error
    attempts = snapshot.get("attempts") or []
    active = [
        a
        for a in attempts
        if a.get("state") in checkout_attempts_repo.ACTIVE_COMPATIBLE_STATES
        and _gm7_terminal_proof(snapshot, a) is None
    ]
    if active:
        return active[0], None
    # Every unresolved predecessor matters, not only the latest interval row.
    for attempt in attempts:
        if attempt.get("state") == "paid_applied":
            continue
        if attempt.get("state") == "superseded":
            successor = next(
                (a for a in attempts if str(a["id"]) == str(attempt.get("superseded_by_attempt_id"))), None
            )
            if successor is None:
                return None, "checkout_successor_missing"
            continue
        if not _gm7_safe_restart(
            attempt,
            _gm7_order(snapshot, attempt),
            snapshot.get("payments") or [],
            terminal_evidence=_gm7_terminal_proof(snapshot, attempt),
        ):
            return None, "checkout_terminal_state_unverified"
    return None, None


def _gm7_safe_restart(attempt, order, payments, *, terminal_evidence=None) -> bool:
    metadata = attempt.get("metadata") or {}
    if metadata.get("gm7_reconciliation_required"):
        return False
    if metadata.get("gm7_replacement") and not isinstance(terminal_evidence, commercial.TerminalCheckoutEvidence):
        return False
    if any(str(p.get("order_id")) == str(attempt.get("order_id")) for p in payments):
        return False
    if attempt.get("state") == "create_failed" and not attempt.get("stripe_checkout_id"):
        failure = metadata.get("gm7_create_failure") or {}
        return failure.get("version") == 1 and failure.get("provider_creation_rejected") is True
    if not order or order.get("status") not in {"pending", "canceled"}:
        return False
    if any(order.get(k) for k in ("stripe_subscription_id", "stripe_payment_intent", "provider_payment_reference")):
        return False
    if isinstance(terminal_evidence, commercial.TerminalCheckoutEvidence):
        return bool(
            terminal_evidence.attempt_id == str(attempt.get("id"))
            and terminal_evidence.order_id == str(order.get("id"))
            and terminal_evidence.session_id == attempt.get("stripe_checkout_id")
            and attempt.get("state") in {"operator_review", "expired", "superseded"}
        )
    if metadata.get("gm7_replacement"):
        return False
    # Consume the existing Phase5C/5D verified terminal evidence format, or the
    # same form the expiry paths write from Stripe's own expired session. A
    # local state or a passed timestamp alone is not proof of safe restart.
    proof = metadata.get("provider_verification") or {}
    if not isinstance(proof, Mapping):
        return False
    if (
        metadata.get("backfill_phase") not in {"phase5c", "phase5d"}
        and proof.get("provenance") != EXPIRED_CHECKOUT_SESSION_EVIDENCE_PROVENANCE
    ):
        return False
    return bool(
        attempt.get("state") == "expired"
        and proof.get("status") == "verified"
        and proof.get("lifecycle") == "expired_unpaid"
        and proof.get("provider_status") == "expired"
        and proof.get("payment_status") == "unpaid"
        and proof.get("subscription_id") is None
        and proof.get("session_id") == attempt.get("stripe_checkout_id") == order.get("stripe_checkout_id")
        and proof.get("customer_id") == attempt.get("stripe_customer_id") == order.get("stripe_customer_id")
        and str(attempt.get("user_id")) == str(order.get("user_id"))
        and _to_datetime(proof.get("expires_at")) is not None
    )


def _gm7_owns_creation(
    attempt: dict[str, Any] | None, request_id: str,
) -> TypeGuard[dict[str, Any]]:
    metadata = (attempt or {}).get("metadata") or {}
    return bool(
        attempt
        and attempt.get("state") == "creating"
        and metadata.get("gm7_request_id") == request_id
        and not metadata.get("gm7_replacement")
        and not metadata.get("gm7_reconciliation_required")
    )


async def _gm7_admit_reuse(attempt, *, snapshot, membership, requested, user_id, email, conn):
    order = _gm7_order(snapshot, attempt)
    state = attempt.get("state")
    if _is_protected_granted_membership(membership) or membership_tier_from_row(membership) == "paid":
        return None, "active_membership"
    if str(attempt.get("user_id")) != user_id or attempt.get("email") != email:
        return None, "attempt_identity_mismatch"
    if state != "open":
        return None, state or "unknown_attempt_state"
    if not order or str(order.get("user_id")) != user_id or order.get("status") != "pending":
        return None, "attempt_order_requires_reconciliation"
    if (
        order.get("order_type") != "subscription"
        or order.get("course_id")
        or order.get("bundle_id")
        or order.get("stripe_checkout_id") != attempt.get("stripe_checkout_id")
        or order.get("stripe_customer_id") != attempt.get("stripe_customer_id")
    ):
        return None, "attempt_order_identity_mismatch"
    if any(str(p.get("order_id")) == str(order["id"]) for p in snapshot.get("payments", [])):
        return None, "checkout_payment_requires_reconciliation"
    if any(order.get(k) for k in ("stripe_subscription_id", "stripe_payment_intent", "provider_payment_reference")):
        return None, "checkout_payment_requires_reconciliation"
    mapping = snapshot.get("customer_mapping")
    if not mapping or mapping.get("customer_id") != attempt.get("stripe_customer_id"):
        return None, "attempt_customer_mapping_mismatch"
    result = commercial.compare_checkout(requested=requested, attempt=attempt, order=order)
    if result.result != commercial.Compatibility.COMPATIBLE:
        if result.result == commercial.Compatibility.INCOMPATIBLE:
            # A durable blocked claim records the requested comparison. It is
            # not an admitted provider operation and performs no closure.
            await checkout_attempts_repo.transition_ordinary_attempt(
                attempt_id=str(attempt["id"]),
                expected_states=("open",),
                state="operator_review",
                recovery_action="contact_support",
                operator_review_reason=result.reason,
                metadata_patch={
                    "gm7_replacement": {
                        "version": 1,
                        "operation_id": str(uuid4()),
                        "phase": "provider_operation_not_admitted",
                        "requested_terms": commercial.terms_payload(requested),
                        "predecessor_attempt_id": str(attempt["id"]),
                        "predecessor_session_id": attempt.get("stripe_checkout_id"),
                        "recorded_at": datetime.now(timezone.utc).isoformat(),
                    }
                },
                conn=conn,
            )
        return None, result.reason
    expires = _to_datetime(attempt.get("expires_at"))
    launch = _onboarding_checkout_attempt_launch(attempt)
    if expires is None or expires <= datetime.now(timezone.utc) or launch is None:
        return None, "open_attempt_requires_reconciliation"
    return SubscriptionCheckoutResponse(**launch.model_dump()), None


def _gm7_creation_request_matches(attempt, request_snapshot: str) -> bool:
    try:
        stored = attempt["metadata"]["gm7_creation_request"]
        if json.dumps(stored, sort_keys=True, separators=(",", ":")) != request_snapshot:
            return False
        binding = stored["binding"]
        return all(
            str(attempt.get(field)) == binding[key]
            for field, key in (
                ("id", "attempt_id"),
                ("user_id", "subject_id"),
                ("order_id", "order_id"),
                ("provider_idempotency_key_hash", "idempotency_key_hash"),
            )
        )
    except (KeyError, TypeError, ValueError):
        return False


def _gm7_creation_request(
    *,
    user_id,
    attempt_id,
    order_id,
    customer_id,
    key_hash,
    context,
    price,
    interval,
    subscription_data,
    stripe_request_api_version,
    requested_price_id=None,
):
    terms = commercial.terms_payload(
        commercial.ordinary_requested_terms(
            interval=interval.value,
            price_id=str(price.get("id") or "unknown"),
            provider_mode=context.mode.value,
        )
    )
    recurring = price.get("recurring") or {}
    terms["components"][0].update(
        price_id=price.get("id"),
        amount_minor=price.get("unit_amount"),
        currency=price.get("currency"),
        interval=recurring.get("interval"),
        interval_count=recurring.get("interval_count"),
    )
    days = subscription_data.get("trial_period_days")
    if days is not None:
        terms["trial"] = {
            "kind": "duration",
            "reference": "subscription_created",
            "duration_days": days,
            "ends_at": None,
        }
        terms["payment_start"] = {
            "kind": "deferred",
            "reference": "subscription_created",
            "duration_days": days,
            "at": None,
        }
    return {
        "version": 1,
        "provenance": "backend_creation_request",
        "stripe_request_api_version": stripe_request_api_version,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "binding": {
            "subject_id": user_id,
            "attempt_id": attempt_id,
            "order_id": order_id,
            "customer_id": customer_id,
            "session_id": None,
            "request_id": attempt_id,
            "idempotency_key_hash": key_hash,
        },
        "terms": terms,
        "trial_explicitly_requested": days is not None,
        "accepted_parameters": {
            "mode": "subscription",
            "customer": customer_id,
            "line_items": [{"price": requested_price_id or price.get("id"), "quantity": 1}],
            "ui_mode": "embedded",
            "payment_method_collection": "always",
            "subscription_data": json.loads(json.dumps(subscription_data)),
            "expand": [
                "line_items",
                "customer",
                "line_items.data.discounts",
                "line_items.data.taxes",
            ],
        },
    }


def _gm7_creation_confirmation(request, session):
    return commercial.basil_creation_confirmation(request, session)


async def _gm7_creation_failure(
    user_id, attempt_id, code, *, rejected=False, error_type=None, provider_observation=None
):
    async with membership_support_repo.membership_grant_transaction(user_id) as conn:
        current = await checkout_attempts_repo.get_attempt_by_id(attempt_id, conn=conn)
        if not _gm7_owns_creation(current, attempt_id):
            observations = [
                {
                    "observation_id": f"creation-error:{attempt_id}:{code}",
                    "error_code": code,
                    "recorded_at": datetime.now(timezone.utc).isoformat(),
                    "provenance": "late_creation_error",
                }
            ]
            if provider_observation is not None:
                observations.append(provider_observation)
            if current:
                await checkout_attempts_repo.append_ordinary_attempt_evidence(
                    attempt_id=attempt_id,
                    metadata_patch={
                        "gm7_reconciliation_required": True,
                        "gm7_provider_observations": {"version": 1, "items": observations},
                    },
                    conn=conn,
                )
            elif provider_observation is not None:
                await membership_support_repo.insert_billing_log(
                    user_id=user_id,
                    step="gm7_unbound_creation_error",
                    info={"attempt_id": attempt_id, "observations": observations},
                    conn=conn,
                )
            return
        method = (
            checkout_attempts_repo.mark_attempt_create_failed
            if rejected
            else checkout_attempts_repo.mark_attempt_creation_unknown
        )
        metadata = {
            "stripe_error_type": error_type,
            "gm7_create_failure": {
                "version": 1,
                "provider_creation_rejected": rejected,
                "recorded_at": datetime.now(timezone.utc).isoformat(),
                "error_code": code,
            },
        }
        if provider_observation is not None:
            metadata.update(
                gm7_reconciliation_required=True,
                gm7_provider_observations={"version": 1, "items": [provider_observation]},
            )
        await method(
            attempt_id=attempt_id,
            error_code=code,
            conn=conn,
            expected_states=("creating",),
            expected_request_id=attempt_id,
            metadata=metadata,
        )
        if rejected:
            await billing_registry.release_rejected_start(user_id=user_id,reservation_id=attempt_id,conn=conn)
        else:
            await billing_registry.mark_creation_unknown(user_id=user_id,reservation_id=attempt_id,conn=conn)


async def record_ordinary_checkout_replacement_observation(
    user: Mapping[str, Any],
    *,
    attempt_id: str,
    operation_id: str,
    observation: Mapping[str, Any],
    interval: SubscriptionInterval,
) -> dict[str, Any]:
    """Record neutral evidence and re-admit locally; no provider capability.

    This is deliberately not an HTTP endpoint or a provider adapter. Shape
    validation cannot grant provider authority. Even structurally positive
    evidence leaves the concrete handoff/create operation blocked in this act.
    """
    user_id = str(UUID(str(user["id"])))
    email = _normalized_checkout_email(user)
    parsed = commercial.parse_non_payable_observation(observation)
    async with membership_support_repo.membership_grant_transaction(user_id) as conn:
        snapshot = await checkout_attempts_repo.get_ordinary_purchase_snapshot(user_id, conn=conn, for_update=True)
        attempt = next((a for a in snapshot["attempts"] if str(a["id"]) == attempt_id), None)
        if attempt is None or attempt.get("email") != email:
            raise SubscriptionError("Checkoutförsöket kräver manuell kontroll", status_code=409)
        replacement = (attempt.get("metadata") or {}).get("gm7_replacement") or {}
        if replacement.get("operation_id") != operation_id:
            raise SubscriptionError("Checkoutförsöket har ändrats och behöver kontrolleras", status_code=409)
        # Preserve failed/unknown observations too; they never establish closure.
        await checkout_attempts_repo.append_ordinary_attempt_evidence(
            attempt_id=attempt_id,
            metadata_patch={
                "gm7_provider_observations": {
                    "version": 1,
                    "items": [dict(observation)],
                }
            },
            conn=conn,
        )
        reason = "provider_observation_unknown"
        if parsed is not None:
            order = _gm7_order(snapshot, attempt)
            mapping = snapshot.get("customer_mapping") or {}
            identity_matches = bool(
                order
                and parsed.subject_id == user_id
                and parsed.attempt_id == attempt_id
                and parsed.operation_id == operation_id
                and parsed.order_id == str(order["id"])
                and parsed.session_id == attempt.get("stripe_checkout_id") == order.get("stripe_checkout_id")
                and parsed.customer_id
                == attempt.get("stripe_customer_id")
                == order.get("stripe_customer_id")
                == mapping.get("customer_id")
                and parsed.provider == attempt.get("provider")
                and parsed.provider_mode == (attempt.get("metadata") or {}).get("stripe_mode")
            )
            membership = await memberships_repo.get_membership(user_id, conn=conn)
            requested = None
            try:
                context = stripe_mode.resolve_stripe_context()
                config = stripe_mode.resolve_membership_price(interval, context)
                requested = _gm7_requested_terms(membership, interval, context, config)
            except stripe_mode.StripeConfigurationError:
                pass
            try:
                claimed_terms = commercial.normalize_terms(replacement.get("requested_terms"))
            except (TypeError, ValueError, KeyError):
                claimed_terms = None
            changed_request = requested is None or claimed_terms != requested
            payment_conflict = (
                not order
                or order.get("status") != "pending"
                or any(str(p.get("order_id")) == str(attempt.get("order_id")) for p in snapshot["payments"])
                or bool(order and (order.get("stripe_subscription_id") or order.get("stripe_payment_intent")))
                or _gm7_snapshot_blocker(snapshot) is not None
            )
            if not identity_matches:
                reason = "provider_observation_identity_mismatch"
            elif payment_conflict or membership_tier_from_row(membership) == "paid":
                reason = "checkout_payment_requires_reconciliation"
            elif changed_request:
                reason = "replacement_request_changed"
            elif attempt.get("state") != "operator_review":
                reason = "replacement_state_changed"
            else:
                reason = "provider_operation_not_admitted"
        await checkout_attempts_repo.append_ordinary_attempt_evidence(
            attempt_id=attempt_id,
            metadata_patch={
                "gm7_replacement": {
                    **replacement,
                    "phase": "provider_operation_not_admitted",
                    "last_observation_result": reason,
                }
            },
            conn=conn,
        )
    return {"action": "contact_support", "reason": reason, "provider_creation_allowed": False}


def _reusable_reactivation_checkout_response(
    order: Mapping[str, Any],
) -> SubscriptionCheckoutResponse | None:
    metadata = order.get("metadata")
    metadata_mapping = metadata if isinstance(metadata, Mapping) else {}
    client_secret = _as_string(metadata_mapping.get("stripe_client_secret"))
    session_id = _as_string(order.get("stripe_checkout_id")) or _as_string(metadata_mapping.get("stripe_checkout_id"))
    if client_secret and session_id:
        return SubscriptionCheckoutResponse(
            client_secret=client_secret,
            session_id=session_id,
            order_id=str(order["id"]),
        )
    return None


async def _recover_reactivation_checkout_response(
    order: Mapping[str, Any],
) -> SubscriptionCheckoutResponse | None:
    session_id = _as_string(order.get("stripe_checkout_id"))
    if not session_id:
        return None
    stripe_context = stripe_mode.resolve_stripe_context()
    try:
        session = _plain_mapping(await run_in_threadpool(lambda: stripe_account_guard.call(stripe_context, stripe.checkout.Session.retrieve, session_id)))
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise SubscriptionError(
            "Kunde inte återuppta återaktiveringssessionen",
            status_code=502,
        ) from exc

    client_secret = _as_string(session.get("client_secret"))
    if not client_secret:
        raise SubscriptionError(
            "Återaktiveringssessionen kan inte återupptas",
            status_code=409,
        )
    await orders_repo.set_order_checkout_reference(
        order_id=order["id"],
        checkout_id=session_id,
        payment_intent=_as_string(session.get("payment_intent")),
        subscription_id=_as_string(session.get("subscription")),
        customer_id=_as_string(session.get("customer")),
        metadata_patch={
            "stripe_checkout_id": session_id,
            "stripe_client_secret": client_secret,
        },
    )
    return SubscriptionCheckoutResponse(
        client_secret=client_secret,
        session_id=session_id,
        order_id=str(order["id"]),
    )


_MEMBERSHIP_ROW_UNSET: Any = object()


async def defer_membership_billing_until(
    user_id: str,
    until: datetime,
    *,
    membership_before_grant: Mapping[str, Any] | None | Any = _MEMBERSHIP_ROW_UNSET,
) -> str | None:
    if membership_before_grant is _MEMBERSHIP_ROW_UNSET:
        membership_before_grant = await memberships_repo.get_membership(user_id)
    membership = membership_before_grant or {}
    current_expires = _to_datetime(membership.get("expires_at"))
    if current_expires is not None and current_expires >= until:
        return None
    subscription_id = _as_string(membership.get("provider_subscription_id"))
    if not subscription_id:
        return None

    if membership.get('education_credit_recorded'):
        # Gifts keep their established duration rules; once education owns a
        # billing target, all changes share its versioned outbox and floor.
        from ..repositories import education_membership_billing_operations as education_work
        from ..repositories import membership_billing_registry as education_registry
        from ..repositories import education_membership_credits as education_credits
        async with membership_support_repo.membership_grant_transaction(user_id) as conn:
            relation=await education_registry.open_for_user(conn,user_id)
            if not relation or relation['cancel_intent']:return None
            if relation['provider_subscription_id']!=subscription_id:
                raise SubscriptionError('Betalmedlemskapet behöver kontrolleras.',status_code=409)
            entries=await education_credits.journal(conn,user_id)
            source=next((e.id for e in reversed(entries) if hasattr(e,'months')),None)
            if source is None:raise SubscriptionError('Medlemstiden behöver kontrolleras.',status_code=409)
            await education_work.enqueue_credit_change(conn,relation=relation,user_id=user_id,credit_id=source,entitlement_end=until)
        return subscription_id

    try:
        stripe_context = stripe_mode.resolve_stripe_context()
        await run_in_threadpool(
            lambda: stripe_account_guard.call(
                stripe_context,
                stripe.Subscription.modify,  # type: ignore[attr-defined]
                subscription_id,
                trial_end=int(until.timestamp()),
                proration_behavior="none",
            )
        )
    except Exception as exc:  # noqa: BLE001 — Stripe errors must not cancel the gift
        await membership_support_repo.insert_billing_log(
            user_id=user_id,
            step="membership_billing_deferral_failed",
            info={
                "subscription_id": subscription_id,
                "requested_trial_end": until.isoformat(),
                "error": type(exc).__name__,
            },
        )
        return None

    await membership_support_repo.insert_billing_log(
        user_id=user_id,
        step="membership_billing_deferred",
        info={
            "subscription_id": subscription_id,
            "trial_end": until.isoformat(),
            "reason": "overlapping_granted_membership",
        },
    )
    return subscription_id


async def create_membership_reactivation_checkout(
    user: Mapping[str, Any],
) -> SubscriptionCheckoutResponse:
    try:
        stripe_context = stripe_mode.resolve_stripe_context()
        price_config = stripe_mode.resolve_membership_price(
            SubscriptionInterval.month,
            stripe_context,
        )
        price = await stripe_mode.ensure_price_accessible(price_config, stripe_context)
    except stripe_mode.StripeConfigurationError as exc:
        raise SubscriptionConfigError(str(exc)) from exc
    user_id = str(user["id"])
    await _reconcile_billing_inventory_before_start(user_id,stripe_context)
    now = datetime.now(timezone.utc)
    membership = await _resolve_reactivation_eligible_membership(user_id, now=now)
    current_access_ends_at = _required_datetime(
        membership.get("expires_at"),
        "Medlemskapet saknar slutdatum fÃ¶r Ã¥teraktivering",
    )
    reactivation_access_ends_at = current_access_ends_at + timedelta(days=REACTIVATION_EXTENSION_DAYS)
    customer_id = _as_string(membership.get("provider_customer_id")) or (await _get_or_create_customer(user))
    amount_cents, currency = _extract_amount_and_currency(price)
    product_id = _as_string(price.get("product")) or price_config.product_id
    if not product_id:
        raise SubscriptionConfigError("Stripe-priset saknar produktkoppling fÃ¶r Ã¥teraktivering")
    previous_subscription_id = _as_string(membership.get("provider_subscription_id"))
    if not previous_subscription_id:
        raise SubscriptionError(
            "Medlemskapet saknar prenumerations-id fÃ¶r Ã¥teraktivering",
            status_code=409,
        )

    # cancel_at_period_end still is an open paid relation. It cannot authorize
    # the legacy reactivation path to create a second subscription.
    verified_ended_subscription_id = await _gm7_read_ended_settled_subscription(previous_subscription_id)
    if verified_ended_subscription_id is None:
        raise SubscriptionError('Ditt betalmedlemskap finns kvar. Ett andra abonnemang kan inte startas.',status_code=409)

    metadata: dict[str, Any] = {
        "checkout_type": "membership_reactivation",
        "membership_flow": MEMBERSHIP_FLOW_REACTIVATION,
        "source": "purchase",
        "user_id": user_id,
        "interval": SubscriptionInterval.month.value,
        "price_id": price_config.price_id,
        "reactivation_extension_days": REACTIVATION_EXTENSION_DAYS,
        "reactivation_previous_subscription_id": previous_subscription_id,
        "reactivation_original_access_ends_at": current_access_ends_at.isoformat(),
        "reactivation_access_ends_at": reactivation_access_ends_at.isoformat(),
        "stripe_mode": stripe_context.mode.value,
        "idempotency_key_authority": "checkout_order",
    }
    try:
        order = await orders_repo.get_or_create_pending_membership_reactivation_order(
            user_id=user_id,
            amount_cents=amount_cents,
            currency=currency,
            price_id=price_config.price_id,
            previous_subscription_id=previous_subscription_id,
            original_access_ends_at=current_access_ends_at.isoformat(),
            reactivation_access_ends_at=reactivation_access_ends_at.isoformat(),
            metadata=metadata,
            stripe_customer_id=customer_id,
        )
    except database_errors.RaiseException as exc:
        if exc.diag.message_primary != "checkout_active_granted_membership":
            raise
        raise SubscriptionError(
            "Ditt medlemskap är redan ordnat. Fortsätt till appen utan att betala.",
            status_code=409,
        ) from exc
    try:
        await billing_registry.reserve_reactivation(user_id=user_id,order_id=str(order['id']),customer_id=customer_id,
            provider_environment=stripe_context.mode.value,verified_ended_subscription_id=verified_ended_subscription_id)
    except billing_registry.BillingRelationError as exc:
        raise SubscriptionError(exc.message,status_code=409) from exc
    reused_response = _reusable_reactivation_checkout_response(order)
    if reused_response is not None:
        return reused_response
    recovered_response = await _recover_reactivation_checkout_response(order)
    if recovered_response is not None:
        return recovered_response

    customer_id = _as_string(order.get("stripe_customer_id")) or customer_id
    metadata["order_id"] = str(order["id"])
    provider_idempotency_key = derive_checkout_order_idempotency_key(
        stripe_mode=stripe_context.mode.value,
        checkout_type="membership_reactivation",
        order_id=order["id"],
        logical_parts=[
            user_id,
            previous_subscription_id,
            price_config.price_id,
            amount_cents,
            currency,
            current_access_ends_at.isoformat(),
            reactivation_access_ends_at.isoformat(),
        ],
    )
    provider_idempotency_key_hash = checkout_order_idempotency_key_hash(provider_idempotency_key)
    metadata["idempotency_key_hash"] = provider_idempotency_key_hash

    return_url = _build_frontend_url(RETURN_PATH)

    def _create_session() -> dict[str, Any]:
        return stripe_account_guard.call(
            stripe_context,
            stripe.checkout.Session.create,
            mode="subscription",
            customer=customer_id,
            line_items=[
                {"price": price_config.price_id, "quantity": 1},
                {
                    "price_data": {
                        "currency": currency,
                        "unit_amount": amount_cents,
                        "product": product_id,
                    },
                    "quantity": 1,
                },
            ],
            ui_mode="embedded",
            return_url=return_url,
            locale="sv",
            metadata=metadata,
            client_reference_id=str(order["id"]),
            payment_method_collection="always",
            subscription_data={
                "metadata": metadata,
                "trial_end": int(reactivation_access_ends_at.timestamp()),
                "trial_settings": {
                    "end_behavior": {"missing_payment_method": "cancel"},
                },
            },
            idempotency_key=provider_idempotency_key,
        )

    try:
        session = await run_in_threadpool(_create_session)
    except stripe.error.InvalidRequestError as exc:  # type: ignore[attr-defined]
        if getattr(exc, "code", "") == "resource_missing":
            raise SubscriptionConfigError(_price_missing_message(price_config, stripe_context)) from exc
        raise SubscriptionError(_format_invalid_request(exc), status_code=502) from exc
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise SubscriptionError(
            "Stripe-fel vid Ã¥teraktivering av medlemskap",
            status_code=502,
        ) from exc

    client_secret = session.get("client_secret")
    session_id = session.get("id")
    if not isinstance(client_secret, str) or not client_secret:
        raise SubscriptionError("Stripe-session saknar klienthemlighet", status_code=502)
    if not isinstance(session_id, str) or not session_id:
        raise SubscriptionError("Stripe-session saknar id", status_code=502)

    await orders_repo.set_order_checkout_reference(
        order_id=order["id"],
        checkout_id=session_id,
        payment_intent=_as_string(session.get("payment_intent")),
        subscription_id=_as_string(session.get("subscription")),
        customer_id=customer_id,
        metadata_patch={
            "order_id": str(order["id"]),
            "stripe_checkout_id": session_id,
            "stripe_client_secret": client_secret,
            "idempotency_key_hash": provider_idempotency_key_hash,
        },
    )
    await membership_support_repo.insert_billing_log(
        user_id=user_id,
        step="membership_reactivation_checkout_created",
        info={
            "price_id": price_config.price_id,
            "session_id": session_id,
            "order_id": str(order["id"]),
            "previous_subscription_id": previous_subscription_id,
            "original_access_ends_at": current_access_ends_at.isoformat(),
            "reactivation_access_ends_at": reactivation_access_ends_at.isoformat(),
            "extension_days": REACTIVATION_EXTENSION_DAYS,
        },
    )

    return SubscriptionCheckoutResponse(
        client_secret=client_secret,
        session_id=session_id,
        order_id=str(order["id"]),
    )


async def resolve_checkout_session(
    user: Mapping[str, Any],
    *,
    session_id: str,
    order_id: str | None = None,
) -> ResolveCheckoutSessionResponse:
    normalized_session_id = _as_string(session_id)
    if not normalized_session_id or not normalized_session_id.startswith("cs_"):
        raise SubscriptionError("invalid_request", status_code=400)

    try:
        stripe_context = stripe_mode.resolve_stripe_context()
    except stripe_mode.StripeConfigurationError as exc:
        raise SubscriptionError("stripe_unavailable", status_code=503) from exc

    def _retrieve_session() -> Mapping[str, Any]:
        session = stripe_account_guard.call(
            stripe_context,
            stripe.checkout.Session.retrieve,
            normalized_session_id,
            expand=["subscription"],
        )
        return _plain_mapping(session)

    try:
        session = await run_in_threadpool(_retrieve_session)
    except stripe.error.InvalidRequestError as exc:  # type: ignore[attr-defined]
        if getattr(exc, "code", "") == "resource_missing" or getattr(exc, "http_status", None) == 404:
            raise SubscriptionError("not_found", status_code=404) from exc
        raise SubscriptionError("stripe_unavailable", status_code=503) from exc
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise SubscriptionError("stripe_unavailable", status_code=503) from exc

    if _as_string(session.get("id")) != normalized_session_id:
        raise SubscriptionError("invalid_request", status_code=400)

    metadata = _metadata_dict(session)
    checkout_type = str(metadata.get("checkout_type") or "").strip().lower()
    if checkout_type in {"course", "bundle"}:
        raise SubscriptionError("unsupported_checkout_type", status_code=409)
    if str(session.get("mode") or "").strip().lower() != "subscription":
        raise SubscriptionError("invalid_request", status_code=400)
    if checkout_type not in {"membership", "membership_reactivation"}:
        raise SubscriptionError("invalid_request", status_code=400)

    order = await _resolve_checkout_resolution_order(
        user=user,
        session=session,
        requested_order_id=_as_string(order_id),
    )
    resolved_order_id = str(order["id"])
    session_status = str(session.get("status") or "").strip().lower()

    if session_status == "open":
        return _pending_resolution_response(normalized_session_id, resolved_order_id)

    if session_status == "expired":
        status_value = await _cancel_expired_membership_checkout_order(
            order=order,
            payload=session,
        )
        if status_value in {"expired", "canceled"}:
            await _expire_checkout_attempt_for_resolved_session(order=order, session=session)
        amount_total, currency = _session_amount_fields(session) if status_value == "already_resolved" else (None, None)
        return ResolveCheckoutSessionResponse(
            resolution_status=status_value,
            session_id=normalized_session_id,
            order_id=resolved_order_id,
            entry_state_refresh_required=True,
            amount_total=amount_total,
            currency=currency,
        )

    if session_status != "complete":
        return _pending_resolution_response(normalized_session_id, resolved_order_id)

    subscription_payload = _expanded_subscription_payload(session)
    if not _subscription_is_active_or_trialing(subscription_payload):
        return _pending_resolution_response(normalized_session_id, resolved_order_id)

    effect_applied = await _membership_checkout_effect_applied(
        order=order,
        payload=session,
    )
    if not effect_applied:
        return _pending_resolution_response(normalized_session_id, resolved_order_id)

    amount_total, currency = _session_amount_fields(session)
    return ResolveCheckoutSessionResponse(
        resolution_status="already_resolved",
        session_id=normalized_session_id,
        order_id=resolved_order_id,
        entry_state_refresh_required=True,
        amount_total=amount_total,
        currency=currency,
    )


async def cancel_subscription_intent(
    user: Mapping[str, Any],
    *,
    subscription_id: str | None = None,
) -> dict[str, Any]:
    try:
        stripe_context = stripe_mode.resolve_stripe_context()
    except stripe_mode.StripeConfigurationError as exc:
        raise SubscriptionConfigError(str(exc)) from exc

    user_id = str(user["id"])
    resolution = await _resolve_membership_subscription(
        user_id,
        requested_subscription_id=subscription_id,
    )
    resolved_subscription_id = resolution.subscription_id
    local_status = str(resolution.membership.get("status") or "").strip().lower()
    if local_status == "canceled":
        return await _record_cancel_subscription_intent(
            user_id=user_id,
            subscription_id=resolved_subscription_id,
            cancel_at_period_end=True,
            current_period_end=_to_datetime(resolution.membership.get("expires_at")),
            no_op_reason="local_membership_already_canceled",
            provider_mutation_performed=False,
        )

    def _retrieve_subscription() -> Mapping[str, Any]:
        return _plain_mapping(
            stripe_account_guard.call(stripe_context, stripe.Subscription.retrieve, resolved_subscription_id)  # type: ignore[attr-defined]
        )

    try:
        subscription = await run_in_threadpool(_retrieve_subscription)
    except stripe.error.InvalidRequestError as exc:  # type: ignore[attr-defined]
        raise SubscriptionError("Stripe kunde inte hitta prenumerationen", status_code=400) from exc
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise SubscriptionError("Stripe-fel vid prenumerationskontroll", status_code=502) from exc

    no_op_reason = _cancel_subscription_no_op_reason(subscription)
    if no_op_reason:
        return await _record_cancel_subscription_intent(
            user_id=user_id,
            subscription_id=resolved_subscription_id,
            cancel_at_period_end=bool(subscription.get("cancel_at_period_end"))
            or no_op_reason == "stripe_subscription_already_canceled",
            current_period_end=_to_datetime(subscription.get("current_period_end")),
            no_op_reason=no_op_reason,
            provider_mutation_performed=False,
        )

    def _submit_cancel_intent() -> Mapping[str, Any]:
        return _plain_mapping(
            stripe_account_guard.call(
                stripe_context,
                stripe.Subscription.modify,  # type: ignore[attr-defined]
                resolved_subscription_id,
                cancel_at_period_end=True,
            )
        )

    try:
        updated = await run_in_threadpool(_submit_cancel_intent)
    except stripe.error.InvalidRequestError as exc:  # type: ignore[attr-defined]
        raise SubscriptionError(
            "Stripe kunde inte registrera avsiktsavbokningen",
            status_code=400,
        ) from exc
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise SubscriptionError("Stripe-fel vid avbokningsintention", status_code=502) from exc

    return await _record_cancel_subscription_intent(
        user_id=user_id,
        subscription_id=resolved_subscription_id,
        cancel_at_period_end=bool(updated.get("cancel_at_period_end")),
        current_period_end=_to_datetime(updated.get("current_period_end")),
        provider_mutation_performed=True,
    )


async def _record_cancel_subscription_intent(
    *,
    user_id: str,
    subscription_id: str,
    cancel_at_period_end: bool,
    current_period_end: datetime | None,
    no_op_reason: str | None = None,
    provider_mutation_performed: bool = False,
) -> dict[str, Any]:
    info: dict[str, Any] = {
        "subscription_id": subscription_id,
        "cancel_at_period_end": cancel_at_period_end,
        "current_period_end": current_period_end.isoformat() if current_period_end else None,
        "provider_mutation_performed": provider_mutation_performed,
    }
    if no_op_reason:
        info["no_op"] = True
        info["no_op_reason"] = no_op_reason

    if cancel_at_period_end:
        await billing_registry.record_confirmed_cancel(user_id,subscription_id)
    await membership_support_repo.insert_billing_log(
        user_id=user_id,
        step="cancel_subscription_intent_submitted",
        info=info,
    )
    response: dict[str, Any] = {
        "ok": True,
        "provider": "stripe",
        "subscription_id": subscription_id,
        "cancel_at_period_end": cancel_at_period_end,
        "current_period_end": current_period_end.isoformat() if current_period_end else None,
        "provider_mutation_performed": provider_mutation_performed,
        "message": "Avslutningen är mottagen. Du behåller åtkomsten till periodens slut och debiteras inte igen.",
    }
    if no_op_reason:
        response["no_op"] = True
        response["no_op_reason"] = no_op_reason
    return response


async def verify_stripe_subscription_cancel_at_period_end(
    subscription_id: str,
) -> dict[str, Any] | None:
    normalized_subscription_id = str(subscription_id or "").strip()
    if not normalized_subscription_id:
        return None

    try:
        stripe_context = stripe_mode.resolve_stripe_context()
    except stripe_mode.StripeConfigurationError:
        return None

    def _retrieve_subscription() -> Mapping[str, Any]:
        return _plain_mapping(
            stripe_account_guard.call(
                stripe_context,
                stripe.Subscription.retrieve,  # type: ignore[attr-defined]
                normalized_subscription_id
            )
        )

    try:
        subscription = await run_in_threadpool(_retrieve_subscription)
    except (stripe.error.StripeError, stripe_account_guard.StripeAccountVerificationError):  # type: ignore[attr-defined]
        return None

    if not bool(subscription.get("cancel_at_period_end")):
        return None

    response = {
        "subscription_id": normalized_subscription_id,
        "cancel_at_period_end": True,
        "current_period_end": _to_datetime(subscription.get("current_period_end")),
    }
    customer_id = _stripe_reference_id(subscription.get("customer"))
    if customer_id:
        response["customer_id"] = customer_id
    return response


async def external_provider_cancel_subscription_intent(
    user: Mapping[str, Any],
    *,
    provider: str,
) -> dict[str, Any]:
    normalized_provider = _normalize_external_cancel_provider(provider)
    user_id = str(user["id"])
    membership = await _resolve_active_purchase_membership(
        user_id,
        expected_provider=normalized_provider,
    )
    await membership_support_repo.insert_billing_log(
        user_id=user_id,
        step="external_cancel_subscription_intent_submitted",
        info={
            "provider": normalized_provider,
            "membership_id": _as_string(membership.get("membership_id")),
            "provider_customer_id": _as_string(membership.get("provider_customer_id")),
            "provider_subscription_id": _as_string(membership.get("provider_subscription_id")),
            "provider_mutation_performed": False,
        },
    )
    provider_label = "App Store" if normalized_provider == "apple_iap" else "Google Play"
    return {
        "ok": True,
        "provider": normalized_provider,
        "requires_external_management": True,
        "provider_mutation_performed": False,
        "message": (
            f"Begäran registrerades. Abonnemanget hanteras av {provider_label}; "
            "avsluta det hos betalningsleverantören och uppdatera medlemsstatusen efteråt."
        ),
    }


async def apply_valid_membership_withdrawal(
    user: Mapping[str, Any],
    *,
    subscription_id: str | None = None,
    payment_intent_id: str | None = None,
) -> dict[str, Any]:
    return await _apply_membership_refund_resolution(
        user,
        resolution_kind="withdrawal",
        subscription_id=subscription_id,
        payment_intent_id=payment_intent_id,
    )


async def apply_membership_remedy(
    user: Mapping[str, Any],
    *,
    subscription_id: str | None = None,
    payment_intent_id: str | None = None,
) -> dict[str, Any]:
    return await _apply_membership_refund_resolution(
        user,
        resolution_kind="remedy",
        subscription_id=subscription_id,
        payment_intent_id=payment_intent_id,
    )


async def _apply_membership_refund_resolution(
    user: Mapping[str, Any],
    *,
    resolution_kind: str,
    subscription_id: str | None,
    payment_intent_id: str | None,
) -> dict[str, Any]:
    try:
        stripe_context = stripe_mode.resolve_stripe_context()
    except stripe_mode.StripeConfigurationError as exc:
        raise SubscriptionConfigError(str(exc)) from exc

    user_id = str(user["id"])
    order = await _resolve_membership_purchase_order_for_resolution(
        user_id,
        requested_subscription_id=subscription_id,
    )
    resolved_subscription_id = _as_string(order.get("stripe_subscription_id"))
    if not resolved_subscription_id:
        raise SubscriptionError(
            "Prenumerationen saknar prenumerations-id i köpunderlaget",
            status_code=400,
        )
    resolved_payment_intent = await _resolve_membership_refund_payment_intent(
        order,
        requested_payment_intent=payment_intent_id,
    )

    def _cancel_now() -> dict[str, Any]:
        return stripe_account_guard.call(
            stripe_context,
            stripe.Subscription.cancel,  # type: ignore[attr-defined]
            resolved_subscription_id
        )

    def _create_refund() -> dict[str, Any]:
        return stripe_account_guard.call(
            stripe_context,
            stripe.Refund.create,
            payment_intent=resolved_payment_intent,
            metadata={
                "resolution_kind": resolution_kind,
                "order_id": str(order["id"]),
                "checkout_type": "membership",
                "user_id": user_id,
            },
        )

    try:
        await run_in_threadpool(_cancel_now)
    except stripe.error.InvalidRequestError as exc:  # type: ignore[attr-defined]
        raise SubscriptionError(
            "Stripe kunde inte stoppa framtida dragningar för medlemskapet",
            status_code=400,
        ) from exc
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise SubscriptionError(
            "Stripe-fel vid stopp av framtida medlemskapsdragningar",
            status_code=502,
        ) from exc

    try:
        await run_in_threadpool(_create_refund)
    except stripe.error.InvalidRequestError as exc:  # type: ignore[attr-defined]
        raise SubscriptionError(
            "Stripe kunde inte skapa medlemskapsåterbetalningen",
            status_code=400,
        ) from exc
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise SubscriptionError(
            "Stripe-fel vid medlemskapsåterbetalning",
            status_code=502,
        ) from exc

    now = datetime.now(timezone.utc)
    membership, _ = await _write_payment_membership_state(
        user_id,
        status="expired",
        effective_at=None,
        expires_at=now,
        canceled_at=now,
        ended_at=now,
        # A refund must revoke the corresponding access time.
        allow_downgrade=True,
    )
    log_info = {
        "order_id": str(order["id"]),
        "subscription_id": resolved_subscription_id,
        "payment_intent_id": resolved_payment_intent,
    }
    await membership_support_repo.insert_billing_log(
        user_id=user_id,
        step=f"membership_{resolution_kind}_applied",
        info=log_info,
    )
    await sync_onboarding_state(user_id)
    return {
        "ok": True,
        "membership": membership,
        "order_id": str(order["id"]),
        "subscription_id": resolved_subscription_id,
        "payment_intent_id": resolved_payment_intent,
        "resolution_kind": resolution_kind,
    }


async def handle_webhook(payload: bytes, signature: str | None) -> None:
    try:
        stripe_context = stripe_mode.resolve_stripe_context()
        secret, _ = stripe_mode.resolve_webhook_secret("billing", stripe_context)
    except stripe_mode.StripeConfigurationError as exc:
        raise SubscriptionConfigError(str(exc)) from exc
    if not signature:
        raise SubscriptionError("Stripe-signatur saknas")

    try:
        event = stripe.Webhook.construct_event(
            payload=payload.decode("utf-8"),
            sig_header=signature,
            secret=secret,
        )
    except ValueError as exc:
        raise SubscriptionError("Ogiltig Stripe-payload") from exc
    except stripe.error.SignatureVerificationError as exc:  # type: ignore[attr-defined]
        raise SubscriptionError("Ogiltig Stripe-signatur") from exc

    await process_event(event)


async def process_event(event: Mapping[str, Any]) -> None:
    event_type = str(event.get("type") or "")
    data_object = event.get("data", {}).get("object", {})
    if not isinstance(data_object, Mapping):
        logger.debug("Stripe membership event missing object payload: %s", event_type)
        return

    # A conflicting relation is retained for operator reconciliation before
    # an older membership writer can replace the member's existing rights.
    try:
        admitted = await billing_registry.observe_stripe_event(event)
    except billing_registry.BillingRelationError as exc:
        raise SubscriptionError(exc.message,status_code=409) from exc
    if admitted is None:
        return

    if settings.education_membership_billing_worker_enabled and event_type in ('invoice.paid','invoice.payment_succeeded'):
        from .education_membership_invoice_service import reconcile_verified_invoice_event
        await reconcile_verified_invoice_event(event)

    async with _gm7_financial_event_transaction(
        event_type, data_object, provider_event_id=_as_string(event.get("id"))
    ) as gm7_context:
        if admitted and (gm7_context is None or not (gm7_context.handled or gm7_context.legacy_checkout_refusal)):
            await _process_membership_event_payload(event_type, data_object, gm7_context)
    await _gm7_after_event_commit(gm7_context)
    if not admitted:
        # Keep late financial lineage from superseded attempts even when the
        # single-relation registry has isolated a conflict. It grants nothing.
        if gm7_context is not None and gm7_context.handled:
            return
        raise SubscriptionError('Betalmedlemskapet kräver manuell kontroll',status_code=409)
    if gm7_context is not None and gm7_context.legacy_checkout_refusal:
        # HK9 owns this pre-existing case. Its provider cancellation happens
        # only after the short GM7 transaction has committed and released locks.
        with payments_repo.provider_event_scope(gm7_context.event_id):
            await _process_membership_event_payload(event_type, data_object)
    if event_type == "invoice.payment_failed":
        # Send the email only after committing past_due. Delivery errors must preserve the payment event.
        await membership_payment_notice_service.notify_invoice_payment_failed_safely(
            data_object
        )


async def _process_membership_event_payload(
    event_type: str,
    data_object: Mapping[str, Any],
    gm7_context: Any = None,
) -> None:
    kwargs = {"gm7_context": gm7_context} if gm7_context is not None else {}
    if event_type in {
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
    }:
        await _handle_membership_checkout_session(data_object, **kwargs)
    elif event_type == "checkout.session.expired":
        if is_membership_checkout_session(data_object):
            await _handle_membership_checkout_session_expired(data_object, **kwargs)
        else:
            logger.debug("Ignoring non-membership checkout expiration")
    elif event_type == "customer.subscription.created":
        await _handle_subscription_created(data_object, **kwargs)
    elif event_type == "customer.subscription.updated":
        await _handle_subscription_updated(data_object, **kwargs)
    elif event_type == "customer.subscription.deleted":
        await _handle_subscription_deleted(data_object, **kwargs)
    elif event_type in {"invoice.paid", "invoice.payment_succeeded"}:
        await _handle_invoice_payment_succeeded(data_object, **kwargs)
    elif event_type == "invoice_payment.paid":
        # Companion event to ``invoice.paid`` carrying an ``invoice_payment``
        # object, which has no lines/customer/subscription fields. The paired
        # ``invoice.paid`` already settles the membership, so ignore this one
        # rather than resolving an order from a payload that cannot supply it.
        logger.debug("Ignoring invoice_payment.paid; settled via invoice.paid")
    elif event_type == "invoice.payment_failed":
        await _handle_invoice_payment_failed(data_object, **kwargs)
    else:
        logger.debug("Unhandled membership event: %s", event_type)


async def ensure_completed_event_effect_applied(event: Mapping[str, Any]) -> bool:
    event_type = str(event.get("type") or "")
    data_object = event.get("data", {}).get("object", {})
    if not isinstance(data_object, Mapping):
        return False

    if event_type in {
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
    }:
        if is_membership_checkout_session(data_object):
            async with _gm7_financial_event_transaction(
                event_type, data_object, provider_event_id=_as_string(event.get("id"))
            ) as gm7_context:
                if gm7_context is None or not (gm7_context.handled or gm7_context.legacy_checkout_refusal):
                    kwargs = {"gm7_context": gm7_context} if gm7_context is not None else {}
                    await _ensure_membership_checkout_session_applied(data_object, **kwargs)
            await _gm7_after_event_commit(gm7_context)
            if gm7_context is not None and gm7_context.legacy_checkout_refusal:
                with payments_repo.provider_event_scope(gm7_context.event_id):
                    await _ensure_membership_checkout_session_applied(data_object)
            return True
    return False


async def _finish_membership_checkout_attempt(
    *,
    attempt: Mapping[str, Any],
    payload: Mapping[str, Any],
    settlement: Mapping[str, bool],
    conn: Any = None,
) -> None:
    kwargs = {"conn": conn} if conn is not None else {}
    if attempt.get("state") == "superseded" or attempt.get("superseded_by_attempt_id"):
        await _gm7_preserve_superseded_attempt_event(
            attempt,
            payload,
            reason="completed_event_for_superseded_attempt",
            conn=conn,
        )
        raise SubscriptionError("Checkoutförsöket kräver manuell kontroll", status_code=409)
    if settlement.get("membership_requires_review"):
        attempt_id = _as_string(attempt.get("id"))
        if attempt_id:
            await checkout_attempts_repo.mark_attempt_operator_review(
                attempt_id=attempt_id,
                reason="granted_membership_checkout_conflict",
                metadata=_checkout_attempt_event_metadata(payload),
                **kwargs,
            )
        return
    await _mark_checkout_attempt_paid_applied(attempt=attempt, payload=payload, **kwargs)


async def _handle_membership_checkout_session(
    payload: Mapping[str, Any],
    *,
    gm7_context: Any = None,
) -> None:
    kwargs = {"conn": gm7_context.conn} if gm7_context is not None else {}
    metadata = _metadata_dict(payload)
    order = await _resolve_membership_order(
        metadata=metadata,
        checkout_id=_as_string(payload.get("id")),
        payment_intent_id=_as_string(payload.get("payment_intent")),
        **kwargs,
    )
    _validate_membership_session_user(metadata=metadata, order=order)
    attempt = await _resolve_checkout_attempt_for_session(
        payload=payload,
        order=order,
        **kwargs,
    )
    if attempt is not None:
        attempt = await _mark_checkout_attempt_settlement_pending(
            attempt=attempt,
            payload=payload,
            **kwargs,
        )
    settlement = await _settle_membership_checkout_session(order=order, payload=payload, **kwargs)
    if settlement.get("order_marked_paid"):
        # MPI-F: stamp the settled amount/time onto the stored Meta signal,
        # atomically with the settlement; the worker sends after commit.
        await meta_capi_service.record_paid_order(
            order,
            amount_cents=_resolved_amount_cents(payload.get("amount_total"), order.get("amount_cents")),
            currency=str(payload.get("currency") or order.get("currency") or "sek"),
            paid_at=datetime.now(timezone.utc),
            conn=kwargs.get("conn"),
        )
    if gm7_context is not None:
        gm7_context.sync_required = any(
            settlement.get(key)
            for key in (
                "order_marked_paid",
                "payment_recorded",
                "membership_activated",
            )
        )
        gm7_context.acquisition_required = bool(
            settlement.get("membership_activated")
        ) and _has_acquisition_intent_metadata(order=order, payload=payload)
    if attempt is not None:
        await _finish_membership_checkout_attempt(
            attempt=attempt,
            payload=payload,
            settlement=settlement,
            **kwargs,
        )
    logger.info(
        "membership checkout settlement applied for user %s from checkout session %s",
        order["user_id"],
        _as_string(payload.get("id")),
        extra={"settlement": settlement},
    )


async def _ensure_membership_checkout_session_applied(
    payload: Mapping[str, Any],
    *,
    gm7_context: Any = None,
) -> None:
    kwargs = {"conn": gm7_context.conn} if gm7_context is not None else {}
    metadata = _metadata_dict(payload)
    order = await _resolve_membership_order(
        metadata=metadata,
        checkout_id=_as_string(payload.get("id")),
        payment_intent_id=_as_string(payload.get("payment_intent")),
        **kwargs,
    )
    _validate_membership_session_user(metadata=metadata, order=order)
    attempt = await _resolve_checkout_attempt_for_session(
        payload=payload,
        order=order,
        **kwargs,
    )
    if attempt is not None:
        attempt = await _mark_checkout_attempt_settlement_pending(
            attempt=attempt,
            payload=payload,
            **kwargs,
        )

    settlement = await _settle_membership_checkout_session(order=order, payload=payload, **kwargs)
    if settlement.get("order_marked_paid"):
        # MPI-F: stamp the settled amount/time onto the stored Meta signal,
        # atomically with the settlement; the worker sends after commit.
        await meta_capi_service.record_paid_order(
            order,
            amount_cents=_resolved_amount_cents(payload.get("amount_total"), order.get("amount_cents")),
            currency=str(payload.get("currency") or order.get("currency") or "sek"),
            paid_at=datetime.now(timezone.utc),
            conn=kwargs.get("conn"),
        )
    if gm7_context is not None:
        gm7_context.sync_required = any(
            settlement.get(key)
            for key in (
                "order_marked_paid",
                "payment_recorded",
                "membership_activated",
            )
        )
        gm7_context.acquisition_required = bool(
            settlement.get("membership_activated")
        ) and _has_acquisition_intent_metadata(order=order, payload=payload)
    if attempt is not None:
        await _finish_membership_checkout_attempt(
            attempt=attempt,
            payload=payload,
            settlement=settlement,
            **kwargs,
        )
    if settlement.get("second_subscription_refused"):
        # Handle a checkout that settled after a different membership became active.
        logger.warning(
            "second membership subscription refused at settlement for user %s",
            order["user_id"],
        )
        return
    if (
        not settlement["order_marked_paid"]
        and not settlement["payment_recorded"]
        and not settlement["membership_activated"]
    ):
        logger.info(
            "membership checkout settlement already complete for user %s",
            order["user_id"],
        )
        return

    logger.warning(
        "Completed Stripe membership checkout event was missing canonical side effects; "
        "repaired settlement for user %s",
        order["user_id"],
    )


async def _handle_membership_checkout_session_expired(
    payload: Mapping[str, Any],
    *,
    gm7_context: Any = None,
) -> None:
    kwargs = {"conn": gm7_context.conn} if gm7_context is not None else {}
    metadata = _metadata_dict(payload)
    order = await _resolve_membership_order(
        metadata=metadata,
        checkout_id=_as_string(payload.get("id")),
        payment_intent_id=_as_string(payload.get("payment_intent")),
        **kwargs,
    )
    _validate_membership_session_user(metadata=metadata, order=order)
    attempt = await _resolve_checkout_attempt_for_session(
        payload=payload,
        order=order,
        **kwargs,
    )
    if attempt is not None:
        state = str(attempt.get("state") or "").strip().lower()
        if state == "superseded" or attempt.get("superseded_by_attempt_id"):
            await _gm7_preserve_superseded_attempt_event(
                attempt,
                payload,
                reason="expired_event_for_superseded_attempt",
                conn=gm7_context.conn if gm7_context else None,
            )
            raise SubscriptionError("Checkoutförsöket kräver manuell kontroll", status_code=409)
        if state in {
            "settlement_pending",
            "paid_applied",
            "operator_review",
            "superseded",
            "create_failed",
        }:
            attempt_id = _as_string(attempt.get("id"))
            if attempt_id:
                await checkout_attempts_repo.mark_attempt_operator_review(
                    attempt_id=attempt_id,
                    reason=f"expired_event_for_{state}_attempt",
                    metadata=_checkout_attempt_event_metadata(payload),
                    **kwargs,
                )
            raise SubscriptionError(
                "Checkoutförsöket kräver manuell kontroll",
                status_code=409,
            )
    status_value = await _cancel_expired_membership_checkout_order(
        order=order,
        payload=payload,
        **kwargs,
    )
    if attempt is None:
        return

    attempt_id = _as_string(attempt.get("id"))
    if not attempt_id:
        return
    if status_value == "already_resolved":
        if str(attempt.get("state") or "").strip().lower() != "paid_applied":
            await checkout_attempts_repo.mark_attempt_operator_review(
                attempt_id=attempt_id,
                reason="expired_event_for_paid_order",
                metadata=_checkout_attempt_event_metadata(payload),
                **kwargs,
            )
        return
    if status_value in {"expired", "canceled"}:
        metadata = _checkout_attempt_event_metadata(payload)
        existing_evidence = _metadata_dict(attempt).get("provider_verification")
        # A redelivered expiry keeps the evidence already written; only the
        # return-URL poll's evidence, which has no event to name, is completed
        # here with Stripe's own event id.
        if not isinstance(existing_evidence, Mapping) or _expiry_evidence_awaits_its_event(existing_evidence):
            evidence = _expired_checkout_session_terminal_evidence(
                payload,
                attempt=attempt,
                order=order,
                event_id=getattr(gm7_context, "event_id", None) or payments_repo.current_provider_event_id(),
            )
            if evidence is not None:
                metadata["provider_verification"] = evidence
        updated = await checkout_attempts_repo.mark_attempt_expired(
            attempt_id=attempt_id,
            metadata=metadata,
            **kwargs,
        )
        if updated is not None and _expired_checkout_session_terminal_evidence(
            payload,attempt=attempt,order=order,
            event_id=getattr(gm7_context,'event_id',None) or payments_repo.current_provider_event_id(),
        ) is not None:
            await billing_registry.release_expired_session(user_id=str(order['user_id']),reservation_id=attempt_id,session=payload,
                conn=gm7_context.conn if gm7_context else None)
        if updated is None:
            await checkout_attempts_repo.mark_attempt_operator_review(
                attempt_id=attempt_id,
                reason="expired_transition_blocked",
                metadata=_checkout_attempt_event_metadata(payload),
                **kwargs,
            )


async def _expire_checkout_attempt_for_resolved_session(
    *,
    order: Mapping[str, Any],
    session: Mapping[str, Any],
) -> None:
    """The return-URL poll learned from Stripe that the session expired: close the attempt.

    Only the attempt bound to exactly this order and session, and not yet
    settled, is written; it receives the same Phase 5D-form evidence as the
    webhook path, read from the session Stripe just returned. Mismatches are
    left alone here: the webhook path owns operator review.
    """
    checkout_id = _as_string(session.get("id"))
    if not checkout_id:
        return
    attempt = await checkout_attempts_repo.get_attempt_by_stripe_checkout_id(checkout_id)
    if attempt is None:
        return
    attempt_id = _as_string(attempt.get("id"))
    state = str(attempt.get("state") or "").strip().lower()
    if (
        not attempt_id
        or _as_string(attempt.get("order_id")) != _as_string(order.get("id"))
        or _as_string(attempt.get("user_id")) != _as_string(order.get("user_id"))
        or attempt.get("superseded_by_attempt_id")
        or state not in {"creating", "open", "creation_unknown", "expired"}
        or _metadata_dict(attempt).get("gm7_replacement")
    ):
        return
    existing_evidence = _metadata_dict(attempt).get("provider_verification")
    already_closed = state == "expired"
    if already_closed and isinstance(existing_evidence, Mapping):
        # Closed with its evidence: a repeated visit to the return URL changes nothing.
        return
    metadata = _checkout_attempt_event_metadata(session)
    if not isinstance(existing_evidence, Mapping):
        evidence = _expired_checkout_session_terminal_evidence(session, attempt=attempt, order=order, event_id=None)
        if evidence is not None:
            metadata["provider_verification"] = evidence
        elif already_closed:
            # Closed the old way and Stripe's session yields no proof: nothing to write.
            return
    await checkout_attempts_repo.mark_attempt_expired(attempt_id=attempt_id, metadata=metadata)
    await billing_registry.release_expired_session(user_id=str(order['user_id']),reservation_id=attempt_id,session=session)


async def _resolve_checkout_attempt_for_session(
    *,
    payload: Mapping[str, Any],
    order: Mapping[str, Any],
    conn: Any = None,
) -> dict[str, Any] | None:
    kwargs = {"conn": conn} if conn is not None else {}
    checkout_id = _as_string(payload.get("id"))
    if not checkout_id:
        return None
    attempt = await checkout_attempts_repo.get_attempt_by_stripe_checkout_id(
        checkout_id,
        **kwargs,
    )
    if attempt is None:
        return None

    attempt_id = _as_string(attempt.get("id"))

    async def _operator_review(reason: str) -> None:
        if attempt_id:
            if attempt.get("state") == "superseded" or attempt.get("superseded_by_attempt_id"):
                await _gm7_preserve_superseded_attempt_event(attempt, payload, reason=reason, conn=conn)
                return
            await checkout_attempts_repo.mark_attempt_operator_review(
                attempt_id=attempt_id,
                reason=reason,
                metadata=_checkout_attempt_event_metadata(payload),
                **kwargs,
            )

    order_id = _as_string(order.get("id"))
    attempt_order_id = _as_string(attempt.get("order_id"))
    if not attempt_order_id or not order_id or attempt_order_id != order_id:
        await _operator_review("attempt_order_mismatch")
        raise SubscriptionError(
            "Checkoutförsöket matchar inte ordern",
            status_code=409,
        )

    order_user_id = _as_string(order.get("user_id"))
    attempt_user_id = _as_string(attempt.get("user_id"))
    if not attempt_user_id or not order_user_id or attempt_user_id != order_user_id:
        await _operator_review("attempt_user_mismatch")
        raise SubscriptionError(
            "Checkoutförsöket matchar inte användaren",
            status_code=409,
        )

    payload_customer_id = _stripe_reference_id(payload.get("customer"))
    attempt_customer_id = _as_string(attempt.get("stripe_customer_id"))
    order_customer_id = _as_string(order.get("stripe_customer_id"))
    if payload_customer_id and attempt_customer_id and payload_customer_id != attempt_customer_id:
        await _operator_review("attempt_customer_mismatch")
        raise SubscriptionError(
            "Checkoutförsöket matchar inte Stripe-kunden",
            status_code=409,
        )
    if payload_customer_id and order_customer_id and payload_customer_id != order_customer_id:
        await _operator_review("order_customer_mismatch")
        raise SubscriptionError(
            "Checkoutförsöket matchar inte orderns Stripe-kund",
            status_code=409,
        )

    metadata_attempt_id = _as_string(_metadata_dict(payload).get("checkout_attempt_id"))
    if metadata_attempt_id and attempt_id and metadata_attempt_id != attempt_id:
        await _operator_review("metadata_attempt_mismatch")
        raise SubscriptionError(
            "Checkoutförsöket matchar inte metadata",
            status_code=409,
        )

    return attempt


async def _mark_checkout_attempt_settlement_pending(
    *,
    attempt: Mapping[str, Any],
    payload: Mapping[str, Any],
    conn: Any = None,
) -> dict[str, Any]:
    kwargs = {"conn": conn} if conn is not None else {}
    attempt_id = _as_string(attempt.get("id"))
    state = str(attempt.get("state") or "").strip().lower()
    if not attempt_id:
        raise SubscriptionError("Checkoutförsöket saknar id", status_code=409)
    if state == "paid_applied":
        return dict(attempt)
    if state == "superseded" or attempt.get("superseded_by_attempt_id"):
        await _gm7_preserve_superseded_attempt_event(
            attempt,
            payload,
            reason="completed_event_for_superseded_attempt",
            conn=conn,
        )
        raise SubscriptionError("Checkoutförsöket kräver manuell kontroll", status_code=409)
    if state not in {"creating", "open", "settlement_pending", "creation_unknown"}:
        await checkout_attempts_repo.mark_attempt_operator_review(
            attempt_id=attempt_id,
            reason=f"completed_event_for_{state or 'unknown'}_attempt",
            metadata=_checkout_attempt_event_metadata(payload),
            **kwargs,
        )
        raise SubscriptionError(
            "Checkoutförsöket kräver manuell kontroll",
            status_code=409,
        )

    updated = await checkout_attempts_repo.mark_attempt_settlement_pending(
        attempt_id=attempt_id,
        metadata=_checkout_attempt_event_metadata(payload),
        **kwargs,
    )
    if updated is None:
        await checkout_attempts_repo.mark_attempt_operator_review(
            attempt_id=attempt_id,
            reason="settlement_pending_transition_blocked",
            metadata=_checkout_attempt_event_metadata(payload),
            **kwargs,
        )
        raise SubscriptionError(
            "Checkoutförsöket kräver manuell kontroll",
            status_code=409,
        )
    return updated


async def _mark_checkout_attempt_paid_applied(
    *,
    attempt: Mapping[str, Any],
    payload: Mapping[str, Any],
    conn: Any = None,
) -> dict[str, Any]:
    kwargs = {"conn": conn} if conn is not None else {}
    attempt_id = _as_string(attempt.get("id"))
    if not attempt_id:
        raise SubscriptionError("Checkoutförsöket saknar id", status_code=409)
    if attempt.get("state") == "superseded" or attempt.get("superseded_by_attempt_id"):
        await _gm7_preserve_superseded_attempt_event(
            attempt,
            payload,
            reason="paid_applied_for_superseded_attempt",
            conn=conn,
        )
        raise SubscriptionError("Checkoutförsöket kräver manuell kontroll", status_code=409)

    updated = await checkout_attempts_repo.mark_attempt_paid_applied(
        attempt_id=attempt_id,
        metadata=_checkout_attempt_event_metadata(payload),
        **kwargs,
    )
    if updated is None:
        await checkout_attempts_repo.mark_attempt_operator_review(
            attempt_id=attempt_id,
            reason="paid_applied_transition_blocked",
            metadata=_checkout_attempt_event_metadata(payload),
            **kwargs,
        )
        raise SubscriptionError(
            "Checkoutförsöket kräver manuell kontroll",
            status_code=409,
        )
    return updated


def _checkout_attempt_event_metadata(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "session_id": _as_string(payload.get("id")),
        "subscription_id": _stripe_reference_id(payload.get("subscription")),
        "customer_id": _stripe_reference_id(payload.get("customer")),
    }


def _expiry_evidence_awaits_its_event(evidence: Mapping[str, Any]) -> bool:
    """Evidence the return-URL poll wrote before Stripe's event arrived.

    The poll reads the expired session but has no event to name; the webhook
    that follows carries the same facts with the retained event's id.
    """
    return (
        evidence.get("provenance") == EXPIRED_CHECKOUT_SESSION_EVIDENCE_PROVENANCE and evidence.get("event_id") is None
    )


def _expired_checkout_session_terminal_evidence(
    payload: Mapping[str, Any],
    *,
    attempt: Mapping[str, Any],
    order: Mapping[str, Any],
    event_id: str | None,
) -> dict[str, Any] | None:
    session_id = _as_string(payload.get("id"))
    customer_id = _stripe_reference_id(payload.get("customer"))
    if (
        not session_id
        or not customer_id
        or _as_string(payload.get("object")) not in (None, "checkout.session")
        or str(payload.get("mode") or "").strip().lower() != "subscription"
        or payload.get("status") != "expired"
        or payload.get("payment_status") != "unpaid"
        or "subscription" not in payload
        or payload["subscription"] is not None
        or "payment_intent" not in payload
        or payload["payment_intent"] is not None
        or payload.get("invoice") is not None
        or session_id != _as_string(attempt.get("stripe_checkout_id"))
        or session_id != _as_string(order.get("stripe_checkout_id"))
        or customer_id != _as_string(attempt.get("stripe_customer_id"))
        or customer_id != _as_string(order.get("stripe_customer_id"))
        or _as_string(attempt.get("user_id")) != _as_string(order.get("user_id"))
    ):
        return None
    expires_at = _to_datetime(payload.get("expires_at")) or _to_datetime(attempt.get("expires_at"))
    if expires_at is None:
        return None
    created_at = _to_datetime(payload.get("created"))
    return {
        "status": "verified",
        "reason": "provider_session_expired",
        "lifecycle": "expired_unpaid",
        "session_id": session_id,
        "customer_id": customer_id,
        "provider_status": "expired",
        "payment_status": "unpaid",
        "subscription_id": None,
        "expires_at": expires_at.isoformat(),
        "provider_created_at": created_at.isoformat() if created_at else None,
        "provenance": EXPIRED_CHECKOUT_SESSION_EVIDENCE_PROVENANCE,
        "event_id": event_id,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }


def _second_membership_subscription_id(
    *,
    membership: Mapping[str, Any] | None,
    membership_flow: str | None,
    settling_subscription_id: str | None,
) -> str | None:
    if membership_flow == MEMBERSHIP_FLOW_REACTIVATION:
        return None
    settling = _as_string(settling_subscription_id)
    if not settling:
        return None
    if not membership_status.is_membership_row_active(membership):
        return None
    if _canonical_membership_provider(membership or {}) != "stripe":
        return None
    kept = _as_string((membership or {}).get("provider_subscription_id"))
    if not kept or kept == settling:
        return None
    return settling


async def _refuse_second_membership_subscription(
    *,
    order: Mapping[str, Any],
    payload: Mapping[str, Any],
    checkout_id: str,
    subscription_id: str | None,
    customer_id: str | None,
) -> dict[str, bool] | None:
    """Refund a checkout that settles while the account already has an active membership."""
    order_id = str(order["id"])
    user_id = str(order["user_id"])
    refused_subscription_id: str | None = None
    kept_subscription_id = ""

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.transaction():
            locked_order = await orders_repo.get_order_for_update(order_id, conn=conn)
            if locked_order is None:
                return None
            membership = await memberships_repo.get_membership(user_id, conn=conn)
            refused_subscription_id = _second_membership_subscription_id(
                membership=membership,
                membership_flow=_membership_flow(order=locked_order, payload=payload),
                settling_subscription_id=subscription_id,
            )
            if refused_subscription_id is None:
                return None
            kept_subscription_id = (
                _as_string((membership or {}).get("provider_subscription_id")) or ""
            )

            if str(
                locked_order.get("status") or ""
            ).strip().lower() != "canceled" and not (
                locked_order.get("metadata") or {}
            ).get("second_subscription_cancellation"):
                amount_total, _currency = _session_amount_fields(payload)
                money_moved = bool(amount_total)
                await membership_support_repo.insert_billing_log(
                    user_id=user_id,
                    step="membership_second_subscription_refused",
                    info={
                        "order_id": order_id,
                        "session_id": checkout_id,
                        "kept_subscription_id": kept_subscription_id,
                        "refused_subscription_id": refused_subscription_id,
                        "kept_membership_status": str(
                            (membership or {}).get("status") or ""
                        ),
                        "kept_expires_at": (
                            kept_expires_at.isoformat()
                            if (
                                kept_expires_at := _to_datetime(
                                    (membership or {}).get("expires_at")
                                )
                            )
                            else None
                        ),
                        "money_moved": money_moved,
                        "amount_total": amount_total,
                    },
                    conn=conn,
                )
                if not money_moved:
                    # Cancel an uncharged trial order without creating a refund.
                    await orders_repo.mark_membership_order_canceled(
                        order_id,
                        checkout_id=checkout_id,
                        subscription_id=refused_subscription_id,
                        customer_id=customer_id,
                        conn=conn,
                    )

            from . import second_subscription_cancellation as cancellation

            live = payload.get("livemode")
            environment = (
                ("live" if live else "test")
                if type(live) is bool
                else stripe_mode.resolve_stripe_context().mode.value
            )
            amount_total, _ = _session_amount_fields(payload)
            await cancellation.enqueue(
                conn,
                order=locked_order,
                session_id=checkout_id,
                customer_id=customer_id,
                kept_id=kept_subscription_id,
                target_id=refused_subscription_id,
                environment=environment,
                money_moved=bool(amount_total),
            )

    # Best effort fast path. The separate worker can claim this exact order
    # after a crash, a failed provider write, or a lost response.
    await cancellation.process_one(order_id)

    return {
        "order_marked_paid": False,
        "payment_recorded": False,
        "membership_activated": False,
        "second_subscription_refused": True,
    }


async def _settle_membership_checkout_session(
    *,
    order: Mapping[str, Any],
    payload: Mapping[str, Any],
    conn: Any = None,
) -> dict[str, bool]:
    externally_owned = conn is not None
    checkout_id = _as_string(payload.get("id"))
    if not checkout_id:
        raise SubscriptionError(
            "Medlemskapsbekräftelsen saknar checkout-session",
            status_code=500,
        )

    payment_intent_id = _as_string(payload.get("payment_intent"))
    subscription_id = _stripe_reference_id(payload.get("subscription"))
    customer_id = _stripe_reference_id(payload.get("customer"))
    payment_reference = payment_intent_id or checkout_id
    user_id = str(order["user_id"])
    order_id = str(order["id"])
    effective_at = _to_datetime(payload.get("created")) or datetime.now(timezone.utc)

    order_marked_paid = False
    payment_recorded = False
    membership_activated = False
    membership_requires_review = False

    # Recheck membership eligibility at settlement to cover races after checkout creation.
    refusal = (
        None
        if externally_owned
        else await _refuse_second_membership_subscription(
            order=order,
            payload=payload,
            checkout_id=checkout_id,
            subscription_id=subscription_id,
            customer_id=customer_id,
        )
    )
    if refusal is not None:
        return refusal

    async with _gm7_connection_scope(conn) as conn:
        async with conn.transaction():
            referenced_order = await orders_repo.get_order_for_update(order_id, conn=conn)
            if referenced_order is None:
                raise SubscriptionError(
                    "MedlemskapsbekrÃ¤ftelsen kunde inte hitta bestÃ¤llningen",
                    status_code=500,
                )
            _validate_membership_order_for_checkout_resolution(referenced_order)
            if _order_checkout_reference_update_required(
                referenced_order,
                checkout_id=checkout_id,
                payment_intent_id=payment_intent_id,
                subscription_id=subscription_id,
                customer_id=customer_id,
            ):
                updated_order = await orders_repo.set_order_checkout_reference(
                    order_id=order_id,
                    checkout_id=checkout_id,
                    payment_intent=payment_intent_id,
                    subscription_id=subscription_id,
                    customer_id=customer_id,
                    conn=conn,
                )
                if updated_order is None:
                    raise SubscriptionError(
                        "Medlemskapsbekräftelsen kunde inte uppdatera beställningen",
                        status_code=500,
                    )
                referenced_order = updated_order

            settled_order = referenced_order
            if str(referenced_order.get("status") or "").lower() != "paid":
                paid_order = await payments_repo.mark_order_paid(
                    order_id,
                    payment_intent=payment_intent_id,
                    checkout_id=checkout_id,
                    subscription_id=subscription_id,
                    customer_id=customer_id,
                    conn=conn,
                )
                if paid_order is None:
                    raise SubscriptionError(
                        "Medlemskapsbekräftelsen kunde inte markera beställningen som betald",
                        status_code=500,
                    )
                settled_order = paid_order
                order_marked_paid = True

            existing_payment = await payments_repo.get_payment_for_order_by_reference(
                order_id,
                payment_reference,
                status="paid",
                conn=conn,
            )
            if existing_payment is None:
                await payments_repo.record_payment(
                    order_id=order_id,
                    provider="stripe",
                    provider_reference=payment_reference,
                    status="paid",
                    amount_cents=_resolved_amount_cents(
                        payload.get("amount_total"),
                        settled_order.get("amount_cents"),
                    ),
                    currency=str(payload.get("currency") or settled_order.get("currency") or "sek").lower(),
                    metadata={
                        "event": "checkout.session.completed",
                        "checkout_id": checkout_id,
                    },
                    payload=dict(payload),
                    conn=conn,
                )
                payment_recorded = True

            payment_result = payment_settlement.PaidPaymentRecordingResult(
                order_id=order_id,
                provider="stripe",
                provider_reference=payment_reference,
                order_marked_paid=order_marked_paid,
                payment_recorded=payment_recorded,
                existing_paid_payment=existing_payment is not None,
            )
            payment_settlement.assert_paid_payment_result_before_entitlement(payment_result)

            membership_flow = _membership_flow(order=settled_order, payload=payload)
            existing_membership = await memberships_repo.get_membership(
                user_id,
                conn=conn,
            )
            membership_requires_review = _is_protected_granted_membership(existing_membership)
            if membership_requires_review:
                # Keep the order/payment truth above. A previously opened paid
                # checkout cannot take over the grant or trigger cancellation.
                pass
            elif membership_flow == MEMBERSHIP_FLOW_REACTIVATION:
                target_access_ends_at = _reactivation_access_ends_at(
                    order=settled_order,
                    payload=payload,
                )
                if target_access_ends_at is None:
                    raise SubscriptionError(
                        "Medlemskapsåteraktiveringen saknar slutdatum",
                        status_code=500,
                    )
                if not subscription_id:
                    raise SubscriptionError(
                        "Medlemskapsåteraktiveringen saknar prenumerations-id",
                        status_code=500,
                    )
                resolved_access_ends_at = _max_datetime(
                    _to_datetime((existing_membership or {}).get("expires_at")),
                    target_access_ends_at,
                )
                if _reactivation_membership_update_required(
                    existing_membership,
                    target_access_ends_at=target_access_ends_at,
                    subscription_id=subscription_id,
                ):
                    membership = await memberships_repo.upsert_membership_record(
                        user_id,
                        status="active",
                        effective_at=effective_at,
                        expires_at=resolved_access_ends_at,
                        canceled_at=None,
                        ended_at=None,
                        source="purchase",
                        provider="stripe",
                        provider_customer_id=customer_id,
                        provider_subscription_id=subscription_id,
                        conn=conn,
                    )
                    membership_id = None
                    if isinstance(membership, Mapping):
                        membership_id = _as_string(membership.get("id")) or _as_string(membership.get("membership_id"))
                    membership_entitlement = payment_settlement.MembershipEntitlementResult(
                        user_id=user_id,
                        status="active",
                        source="purchase",
                        entitlement_mutated=(
                            isinstance(membership, Mapping)
                            and membership.get("source") == "purchase"
                            and membership.get("provider_subscription_id") == subscription_id
                        ),
                        membership_id=membership_id,
                    )
                    membership_activated = membership_entitlement.entitlement_mutated
                    membership_requires_review = not membership_activated
            elif membership_tier_from_row(existing_membership) != "paid":
                membership = await memberships_repo.upsert_membership_record(
                    user_id,
                    status="active",
                    effective_at=effective_at,
                    expires_at=None,
                    canceled_at=None,
                    ended_at=None,
                    source="purchase",
                    provider="stripe",
                    provider_customer_id=customer_id,
                    provider_subscription_id=subscription_id,
                    conn=conn,
                )
                membership_id = None
                if isinstance(membership, Mapping):
                    membership_id = _as_string(membership.get("id")) or _as_string(membership.get("membership_id"))
                membership_entitlement = payment_settlement.MembershipEntitlementResult(
                    user_id=user_id,
                    status="active",
                    source="purchase",
                    entitlement_mutated=(
                        isinstance(membership, Mapping)
                        and membership.get("source") == "purchase"
                        and membership.get("provider_subscription_id") == subscription_id
                    ),
                    membership_id=membership_id,
                )
                membership_activated = membership_entitlement.entitlement_mutated
                membership_requires_review = not membership_activated

            if membership_requires_review and (order_marked_paid or payment_recorded):
                await membership_support_repo.insert_billing_log(
                    user_id=user_id,
                    step="granted_membership_checkout_conflict",
                    info={
                        "order_id": order_id,
                        "session_id": checkout_id,
                        "subscription_id": subscription_id,
                        "provider_action": "none",
                        "requires_operator_review": True,
                    },
                    conn=conn,
                )
            if order_marked_paid or payment_recorded or membership_activated:
                log_step = (
                    "membership_reactivation_completed"
                    if membership_flow == MEMBERSHIP_FLOW_REACTIVATION
                    else "membership_checkout_completed"
                )
                await membership_support_repo.insert_billing_log(
                    user_id=user_id,
                    step=log_step,
                    info={
                        "order_id": order_id,
                        "session_id": checkout_id,
                        "subscription_id": subscription_id,
                        "membership_flow": membership_flow,
                        "reactivation_access_ends_at": (
                            reactivation_access_ends_at.isoformat()
                            if membership_flow == MEMBERSHIP_FLOW_REACTIVATION
                            and (reactivation_access_ends_at := _reactivation_access_ends_at(
                                order=settled_order,
                                payload=payload,
                            ))
                            else None
                        ),
                        "order_marked_paid": order_marked_paid,
                        "payment_recorded": payment_recorded,
                        "membership_activated": membership_activated,
                    },
                    conn=conn,
                )
            if membership_activated and existing_payment is None and not payment_recorded:
                notification_type = "stripe_membership_activated"
                await notification_service.create_notification(
                    user_id,
                    notification_type,
                    {
                        "order_id": order_id,
                        "checkout_id": checkout_id,
                        "subscription_id": subscription_id,
                        "payment_reference": payment_reference,
                    },
                    f"{notification_type}:{order_id}",
                    conn=conn,
                )
            if membership_activated:
                await welcome_email_service.queue_welcome_email(
                    user_id=user_id,
                    variant="member",
                    order_id=order_id,
                    conn=conn,
                )

    if not externally_owned and (order_marked_paid or payment_recorded or membership_activated):
        await sync_onboarding_state(user_id)
    if not externally_owned and membership_activated:
        from . import intro_per_teacher_autoenrollment_service

        await intro_per_teacher_autoenrollment_service.ensure_intro_enrollment_per_teacher_safely(
            user_id=user_id,
            trigger_source="stripe_membership_settlement",
        )
    if (
        not externally_owned
        and membership_activated
        and _has_acquisition_intent_metadata(
            order=order,
            payload=payload,
        )
    ):
        await acquisition_intent_service.mark_membership_active_by_order(
            order_id=order_id,
            user_id=user_id,
        )

    return {
        "order_marked_paid": order_marked_paid,
        "payment_recorded": payment_recorded,
        "membership_activated": membership_activated,
        "membership_requires_review": membership_requires_review,
    }


def _order_checkout_reference_update_required(
    order: Mapping[str, Any],
    *,
    checkout_id: str,
    payment_intent_id: str | None,
    subscription_id: str | None,
    customer_id: str | None,
) -> bool:
    expected = {
        "stripe_checkout_id": checkout_id,
        "stripe_payment_intent": payment_intent_id,
        "stripe_subscription_id": subscription_id,
        "stripe_customer_id": customer_id,
    }
    for field, value in expected.items():
        if value is not None and _as_string(order.get(field)) != value:
            return True
    return False


async def _handle_subscription_created(payload: Mapping[str, Any], *, gm7_context: Any = None) -> None:
    kwargs = {"conn": gm7_context.conn} if gm7_context is not None else {}
    order = await _sync_membership_order_references(payload, **kwargs)
    membership_flow = _membership_flow(order=order, payload=payload)
    await membership_support_repo.insert_billing_log(
        user_id=str(order["user_id"]),
        step="membership_subscription_created",
        info={
            "order_id": str(order["id"]),
            "subscription_id": _as_string(payload.get("id")),
            "membership_flow": membership_flow,
        },
        **kwargs,
    )
    if membership_flow == MEMBERSHIP_FLOW_SPECIAL_OFFER_ACQUISITION:
        await membership_support_repo.insert_billing_log(
            user_id=str(order["user_id"]),
            step="special_offer_acquisition_subscription_created_waiting_for_checkout_completion",
            info={
                "order_id": str(order["id"]),
                "subscription_id": _as_string(payload.get("id")),
            },
            **kwargs,
        )
        return
    if membership_flow == MEMBERSHIP_FLOW_REACTIVATION:
        await membership_support_repo.insert_billing_log(
            user_id=str(order["user_id"]),
            step="membership_reactivation_subscription_created_waiting_for_payment",
            info={
                "order_id": str(order["id"]),
                "subscription_id": _as_string(payload.get("id")),
            },
            **kwargs,
        )
        return
    if _subscription_is_trialing(payload):
        canonical_status = _canonical_status_from_subscription_payload(payload)
        is_canceling_at_period_end = canonical_status == "canceled"
        await _gm7_apply_membership_state(
            order,
            gm7_context=gm7_context,
            status=canonical_status,
            effective_at=_to_datetime(payload.get("trial_start"))
            or _subscription_item_current_period_start(payload)
            or _to_datetime(payload.get("current_period_start")),
            expires_at=_subscription_expires_at(payload),
            canceled_at=_subscription_canceled_at(payload) if is_canceling_at_period_end else None,
            ended_at=_subscription_ended_at(payload) if canonical_status == "expired" else None,
            step="membership_subscription_trial_cancel_at_period_end"
            if is_canceling_at_period_end
            else "membership_subscription_trial_started",
            info={
                "order_id": str(order["id"]),
                "subscription_id": _as_string(payload.get("id")),
                "canonical_status": canonical_status,
                "trial_end": trial_end.isoformat()
                if (trial_end := _to_datetime(payload.get("trial_end")))
                else None,
            },
        )


async def _ordinary_lifecycle_waits_for_payment(
    order: Mapping[str, Any],
    payload: Mapping[str, Any],
    *,
    conn: Any = None,
) -> bool:
    """Protect initial ordinary settlement without changing existing paid terms."""
    if _membership_flow(order=order, payload=payload) is not None:
        return False
    metadata = (_order_metadata_dict(order), _metadata_dict(payload))
    if not any(item.get("runtime_channel") == "ordinary_self_signup" for item in metadata):
        return False
    kwargs = {"conn": conn} if conn is not None else {}
    membership = await memberships_repo.get_membership(str(order["user_id"]), **kwargs)
    if membership is not None and membership_tier_from_row(membership) != "free":
        return False
    payment = None
    if str(order.get("status") or "").lower() == "paid":
        payment = await payments_repo.get_latest_payment_for_order(
            str(order["id"]),
            status="paid",
            **kwargs,
        )
    if (
        payment is not None
        and str(payment.get("status") or "").lower() == "paid"
        and str(payment.get("order_id") or "") == str(order["id"])
    ):
        return False
    await membership_support_repo.insert_billing_log(
        user_id=str(order["user_id"]),
        step="ordinary_subscription_waiting_for_payment",
        info={"order_id": str(order["id"]), "subscription_id": _as_string(payload.get("id"))},
        **kwargs,
    )
    return True


async def _handle_subscription_updated(payload: Mapping[str, Any], *, gm7_context: Any = None) -> None:
    kwargs = {"conn": gm7_context.conn} if gm7_context is not None else {}
    order = await _sync_membership_order_references(payload, **kwargs)
    subscription_id = _as_string(payload.get("id"))
    if await _ignore_stale_membership_subscription_event(
        order,
        subscription_id=subscription_id,
        event_step="membership_subscription_updated",
        **kwargs,
    ):
        return

    membership_flow = _membership_flow(order=order, payload=payload)
    if (
        membership_flow == MEMBERSHIP_FLOW_SPECIAL_OFFER_ACQUISITION
        and str(order.get("status") or "").lower() != "paid"
    ):
        await membership_support_repo.insert_billing_log(
            user_id=str(order["user_id"]),
            step="special_offer_acquisition_subscription_updated_waiting_for_checkout_completion",
            info={
                "order_id": str(order["id"]),
                "subscription_id": subscription_id,
            },
            **kwargs,
        )
        return
    if membership_flow == MEMBERSHIP_FLOW_REACTIVATION and str(order.get("status") or "").lower() != "paid":
        await membership_support_repo.insert_billing_log(
            user_id=str(order["user_id"]),
            step="membership_reactivation_subscription_updated_waiting_for_payment",
            info={
                "order_id": str(order["id"]),
                "subscription_id": subscription_id,
            },
            **kwargs,
        )
        return

    canonical_status = _canonical_status_from_subscription_payload(payload)
    if (
        canonical_status == "active"
        and str(order.get("status") or "").lower() != "paid"
        and not _subscription_is_trialing(payload)
    ):
        return

    if await _ordinary_lifecycle_waits_for_payment(order, payload, **kwargs):
        raise SubscriptionError("Medlemsbetalningen väntar på bokförd betalning", status_code=409)

    if canonical_status == "past_due":
        latest_invoice_id = _subscription_latest_invoice_id(payload)
        if await _stripe_invoice_already_paid(latest_invoice_id, **kwargs):
            await membership_support_repo.insert_billing_log(
                user_id=str(order["user_id"]),
                step="membership_subscription_updated_past_due_ignored_settled_invoice",
                info={
                    "order_id": str(order["id"]),
                    "subscription_id": subscription_id,
                    "invoice_id": latest_invoice_id,
                },
                **kwargs,
            )
            return

    now = datetime.now(timezone.utc)
    expires_at = _subscription_expires_at(payload)
    if membership_flow == MEMBERSHIP_FLOW_REACTIVATION and canonical_status == "active":
        current_membership = await memberships_repo.get_membership(
            str(order["user_id"]),
            **kwargs,
        )
        expires_at = _max_datetime(
            expires_at,
            _reactivation_access_ends_at(order=order, payload=payload),
            _to_datetime((current_membership or {}).get("expires_at")),
        )
    canceled_at = _subscription_canceled_at(payload)
    ended_at = _subscription_ended_at(payload)

    await _gm7_apply_membership_state(
        order,
        gm7_context=gm7_context,
        status=canonical_status,
        effective_at=_subscription_item_current_period_start(payload)
        or _to_datetime(payload.get("current_period_start")),
        expires_at=expires_at,
        canceled_at=canceled_at if canonical_status == "canceled" else None,
        ended_at=ended_at if canonical_status == "expired" else None,
        step="membership_subscription_updated",
        info={
            "order_id": str(order["id"]),
            "subscription_id": _as_string(payload.get("id")),
            "canonical_status": canonical_status,
            "observed_at": now.isoformat(),
        },
    )


async def _handle_subscription_deleted(payload: Mapping[str, Any], *, gm7_context: Any = None) -> None:
    kwargs = {"conn": gm7_context.conn} if gm7_context is not None else {}
    order = await _sync_membership_order_references(payload, **kwargs)
    if await _ignore_stale_membership_subscription_event(
        order,
        subscription_id=_as_string(payload.get("id")),
        event_step="membership_subscription_deleted",
        **kwargs,
    ):
        return
    if await _ordinary_lifecycle_waits_for_payment(order, payload, **kwargs):
        raise SubscriptionError("Medlemsbetalningen väntar på bokförd betalning", status_code=409)

    now = datetime.now(timezone.utc)
    expires_at = _subscription_expires_at(payload) or now
    canonical_status = "canceled" if expires_at > now else "expired"
    await _gm7_apply_membership_state(
        order,
        gm7_context=gm7_context,
        status=canonical_status,
        effective_at=_subscription_item_current_period_start(payload)
        or _to_datetime(payload.get("current_period_start")),
        expires_at=expires_at,
        canceled_at=_subscription_canceled_at(payload) or now,
        ended_at=_subscription_ended_at(payload) or now,
        step="membership_subscription_deleted",
        info={
            "order_id": str(order["id"]),
            "subscription_id": _as_string(payload.get("id")),
            "canonical_status": canonical_status,
        },
    )


def _resolved_amount_cents(*candidates: Any) -> int:
    for value in candidates:
        if value is not None:
            return int(value)
    return 0


async def _handle_invoice_payment_succeeded(payload: Mapping[str, Any], *, gm7_context: Any = None) -> None:
    kwargs = {"conn": gm7_context.conn} if gm7_context is not None else {}
    order = await _resolve_membership_order_from_invoice(payload, **kwargs)
    subscription_id = _invoice_subscription_id(payload)
    customer_id = _as_string(payload.get("customer"))
    payment_intent_id = _as_string(payload.get("payment_intent"))

    if await _ignore_stale_membership_subscription_event(
        order,
        subscription_id=subscription_id,
        event_step="membership_invoice_payment_succeeded",
        **kwargs,
    ):
        return

    referenced_order = await orders_repo.set_order_checkout_reference(
        order_id=order["id"],
        checkout_id=None,
        payment_intent=payment_intent_id,
        subscription_id=subscription_id,
        customer_id=customer_id,
        **kwargs,
    )
    if referenced_order is not None:
        order = referenced_order
    membership_flow = _membership_flow(order=order, payload=payload)
    if membership_flow == MEMBERSHIP_FLOW_SPECIAL_OFFER_ACQUISITION:
        period = _extract_period(payload)
        await _gm7_apply_membership_state(
            order,
            gm7_context=gm7_context,
            status="active",
            effective_at=period.get("start"),
            expires_at=period.get("end"),
            canceled_at=None,
            ended_at=None,
            step="membership_invoice_payment_succeeded",
            info={
                "order_id": str(order["id"]),
                "invoice_id": _as_string(payload.get("id")),
                "payment_intent": payment_intent_id,
                "membership_flow": membership_flow,
            },
        )
        acquisition_reference = payment_intent_id or _as_string(payload.get("id"))
        if acquisition_reference:
            existing_acquisition_payment = await payments_repo.get_payment_for_order_by_reference(
                order["id"],
                acquisition_reference,
                status="paid",
                **kwargs,
            )
            if existing_acquisition_payment is None:
                await payments_repo.record_payment(
                    order_id=order["id"],
                    provider="stripe",
                    provider_reference=acquisition_reference,
                    status="paid",
                    amount_cents=_resolved_amount_cents(
                        payload.get("amount_paid"),
                        payload.get("amount_due"),
                    ),
                    currency=str(payload.get("currency") or "sek").lower(),
                    metadata={
                        "event": "invoice.payment_succeeded",
                        "invoice_id": _as_string(payload.get("id")),
                        "membership_flow": membership_flow,
                        "order_settled": False,
                    },
                    payload=dict(payload),
                    **kwargs,
                )
        return
    settled_order = await payments_repo.mark_order_paid(
        order["id"],
        payment_intent=payment_intent_id,
        checkout_id=None,
        subscription_id=subscription_id,
        customer_id=customer_id,
        **kwargs,
    )
    settled_order = settled_order or order

    await payments_repo.record_payment(
        order_id=order["id"],
        provider="stripe",
        provider_reference=payment_intent_id or _as_string(payload.get("id")),
        status="paid",
        amount_cents=_resolved_amount_cents(
            payload.get("amount_paid"),
            payload.get("amount_due"),
            settled_order.get("amount_cents"),
        ),
        currency=str(payload.get("currency") or settled_order.get("currency") or "sek").lower(),
        metadata={
            "event": "invoice.payment_succeeded",
            "invoice_id": _as_string(payload.get("id")),
        },
        payload=dict(payload),
        **kwargs,
    )

    period = _extract_period(payload)
    membership_flow = _membership_flow(order=settled_order, payload=payload)
    expires_at = period.get("end")
    if membership_flow == MEMBERSHIP_FLOW_REACTIVATION:
        current_membership = await memberships_repo.get_membership(
            str(order["user_id"]),
            **kwargs,
        )
        expires_at = _max_datetime(
            expires_at,
            _reactivation_access_ends_at(order=settled_order, payload=payload),
            _to_datetime((current_membership or {}).get("expires_at")),
        )
    await _gm7_apply_membership_state(
        settled_order,
        gm7_context=gm7_context,
        status="active",
        effective_at=period.get("start"),
        expires_at=expires_at,
        canceled_at=None,
        ended_at=None,
        step="membership_invoice_payment_succeeded",
        info={
            "order_id": str(order["id"]),
            "invoice_id": _as_string(payload.get("id")),
            "payment_intent": payment_intent_id,
        },
    )


async def _handle_invoice_payment_failed(payload: Mapping[str, Any], *, gm7_context: Any = None) -> None:
    kwargs = {"conn": gm7_context.conn} if gm7_context is not None else {}
    order = await _resolve_membership_order_from_invoice(payload, **kwargs)
    subscription_id = (
        _invoice_subscription_id(payload) if gm7_context is not None else _as_string(payload.get("subscription"))
    )
    customer_id = _as_string(payload.get("customer"))
    payment_intent_id = _as_string(payload.get("payment_intent"))

    if await _ignore_stale_membership_subscription_event(
        order,
        subscription_id=subscription_id,
        event_step="membership_invoice_payment_failed",
        **kwargs,
    ):
        return

    await orders_repo.set_order_checkout_reference(
        order_id=order["id"],
        checkout_id=None,
        payment_intent=payment_intent_id,
        subscription_id=subscription_id,
        customer_id=customer_id,
        **kwargs,
    )
    await payments_repo.record_payment(
        order_id=order["id"],
        provider="stripe",
        provider_reference=payment_intent_id or _as_string(payload.get("id")),
        status="failed",
        amount_cents=int(
            payload.get("amount_due") or payload.get("amount_remaining") or order.get("amount_cents") or 0
        ),
        currency=str(payload.get("currency") or order.get("currency") or "sek").lower(),
        metadata={
            "event": "invoice.payment_failed",
            "invoice_id": _as_string(payload.get("id")),
        },
        payload=dict(payload),
        **kwargs,
    )

    invoice_id = _as_string(payload.get("id"))
    if await _stripe_invoice_already_paid(invoice_id, **kwargs):
        await membership_support_repo.insert_billing_log(
            user_id=str(order["user_id"]),
            step="membership_invoice_payment_failed_ignored_settled_invoice",
            info={
                "order_id": str(order["id"]),
                "invoice_id": invoice_id,
                "subscription_id": subscription_id,
            },
            **kwargs,
        )
        return

    current_membership = await memberships_repo.get_membership(str(order["user_id"]), **kwargs)
    await _gm7_apply_membership_state(
        order,
        gm7_context=gm7_context,
        status="past_due",
        effective_at=current_membership.get("effective_at") if current_membership else None,
        expires_at=current_membership.get("expires_at") if current_membership else None,
        canceled_at=current_membership.get("canceled_at") if current_membership else None,
        ended_at=None,
        step="membership_invoice_payment_failed",
        info={
            "order_id": str(order["id"]),
            "invoice_id": _as_string(payload.get("id")),
            "payment_intent": payment_intent_id,
        },
    )


async def _stripe_invoice_already_paid(invoice_id: str | None, *, conn: Any = None) -> bool:
    """Determine whether the ledger already contains the invoice.paid entry."""
    if not invoice_id:
        return False
    kwargs = {"conn": conn} if conn is not None else {}
    paid = await payments_repo.get_payment_by_provider_invoice(
        "stripe", invoice_id, status="paid", **kwargs
    )
    return paid is not None


def _subscription_latest_invoice_id(payload: Mapping[str, Any]) -> str | None:
    latest_invoice = payload.get("latest_invoice")
    if isinstance(latest_invoice, Mapping):
        latest_invoice = latest_invoice.get("id")
    return _as_string(latest_invoice)


def _extract_amount_and_currency(price: Mapping[str, Any]) -> tuple[int, str]:
    amount_cents = int(price.get("unit_amount") or 0)
    currency = str(price.get("currency") or "sek").lower()
    if amount_cents <= 0:
        raise SubscriptionError("Stripe-priset saknar belopp", status_code=400)
    return amount_cents, currency


def _normalized_checkout_email(user: Mapping[str, Any]) -> str:
    email = str(user.get("email") or "").strip().lower()
    if not email:
        raise SubscriptionError("Användaren saknar e-postadress", status_code=400)
    return email


def derive_checkout_attempt_idempotency_key(
    *,
    attempt_id: str,
    user_id: str,
    email: str,
    product_key: str,
    interval: str,
    runtime_channel: str,
    stripe_mode: str,
) -> str:
    authority = "|".join(
        [
            user_id,
            email,
            product_key,
            interval,
            runtime_channel,
            stripe_mode,
        ]
    )
    authority_hash = hashlib.sha256(authority.encode("utf-8")).hexdigest()
    return f"aveli:checkout_attempt:v1:{stripe_mode}:{attempt_id}:{authority_hash[:32]}"


def _checkout_attempt_idempotency_key_hash(provider_idempotency_key: str) -> str:
    return hashlib.sha256(provider_idempotency_key.encode("utf-8")).hexdigest()


def _onboarding_checkout_none(
    reason: str,
    *,
    entry_state_refresh_required: bool | None = None,
) -> OnboardingCheckoutStateResponse:
    return OnboardingCheckoutStateResponse(
        action=OnboardingCheckoutRecoveryAction.none,
        reason=reason,
        entry_state_refresh_required=entry_state_refresh_required,
    )


def _onboarding_checkout_restart(reason: str) -> OnboardingCheckoutStateResponse:
    return OnboardingCheckoutStateResponse(
        action=OnboardingCheckoutRecoveryAction.restart_checkout,
        reason=reason,
    )


def _onboarding_checkout_wait(reason: str) -> OnboardingCheckoutStateResponse:
    return OnboardingCheckoutStateResponse(
        action=OnboardingCheckoutRecoveryAction.wait_for_settlement,
        reason=reason,
        retry_after_ms=CHECKOUT_RESOLUTION_RETRY_AFTER_MS,
        entry_state_refresh_required=True,
    )


def _onboarding_checkout_support(reason: str) -> OnboardingCheckoutStateResponse:
    return OnboardingCheckoutStateResponse(
        action=OnboardingCheckoutRecoveryAction.contact_support,
        reason=reason,
    )


def _onboarding_checkout_resume(
    *,
    reason: str,
    launch: OnboardingCheckoutLaunchData,
) -> OnboardingCheckoutStateResponse:
    return OnboardingCheckoutStateResponse(
        action=OnboardingCheckoutRecoveryAction.resume_checkout,
        reason=reason,
        launch=launch,
    )


async def _project_onboarding_checkout_attempt(
    attempt: Mapping[str, Any],
    *,
    expected_user_id: str,
    expected_email: str,
    requested: commercial.CommercialTerms | None = None,
    snapshot: Mapping[str, Any] | None = None,
    conn: Any | None = None,
    concluded_purchase_explained: bool = False,
) -> OnboardingCheckoutStateResponse:
    state = str(attempt.get("state") or "").strip().lower()
    attempt_user_id = _as_string(attempt.get("user_id"))
    if attempt_user_id != expected_user_id:
        return _onboarding_checkout_support("attempt_user_mismatch")

    attempt_email = str(attempt.get("email") or "").strip().lower()
    if attempt_email != expected_email:
        return _onboarding_checkout_support("attempt_email_mismatch")

    order, order_error = await _resolve_attempt_order_for_projection(
        attempt,
        expected_user_id=expected_user_id,
        conn=conn,
    )
    if order_error is not None:
        return _onboarding_checkout_support(order_error)

    order_status = str((order or {}).get("status") or "").strip().lower()
    if order_status == "paid" and state != "paid_applied":
        return _onboarding_checkout_wait("paid_order_waiting_for_membership")

    terminal_evidence = _gm7_terminal_proof(snapshot or {}, attempt)
    if terminal_evidence is not None and _gm7_safe_restart(
        attempt,
        order,
        (snapshot or {}).get("payments", []),
        terminal_evidence=terminal_evidence,
    ):
        return _onboarding_checkout_restart("verified_terminal_checkout")

    if state in OPEN_CHECKOUT_ATTEMPT_STATES:
        if order is None:
            return _onboarding_checkout_support("open_attempt_missing_order")
        if order_status != "pending":
            return _onboarding_checkout_support("open_attempt_order_not_pending")
        expires_at = _to_datetime(attempt.get("expires_at"))
        if expires_at is None:
            return _onboarding_checkout_support("open_attempt_missing_expires_at")
        if expires_at <= datetime.now(timezone.utc):
            return _onboarding_checkout_support("open_attempt_expired_without_reconciliation")
        launch = _onboarding_checkout_attempt_launch(attempt)
        if launch is None:
            return _onboarding_checkout_support("open_attempt_missing_launch_data")
        if snapshot is not None:
            mapping = snapshot.get("customer_mapping")
            if not mapping or mapping.get("customer_id") != attempt.get("stripe_customer_id"):
                return _onboarding_checkout_support("attempt_customer_mapping_mismatch")
            if any(str(p.get("order_id")) == str(order["id"]) for p in snapshot.get("payments", [])):
                return _onboarding_checkout_support("checkout_payment_requires_reconciliation")
        decision = commercial.compare_checkout(requested=requested, attempt=attempt, order=order)
        if decision.result != commercial.Compatibility.COMPATIBLE:
            return _onboarding_checkout_support(decision.reason)
        return _onboarding_checkout_resume(
            reason="open_attempt",
            launch=launch,
        )

    if state in WAIT_CHECKOUT_ATTEMPT_STATES:
        if state == "settlement_pending" and order is None:
            return _onboarding_checkout_support("settlement_attempt_missing_order")
        return _onboarding_checkout_wait(state or "attempt_waiting")

    if state in SUPPORT_CHECKOUT_ATTEMPT_STATES:
        return _onboarding_checkout_support(state or "attempt_requires_support")

    if state in RESTARTABLE_CHECKOUT_ATTEMPT_STATES:
        if _gm7_safe_restart(attempt, order, (snapshot or {}).get("payments", [])):
            return _onboarding_checkout_restart(state)
        return _onboarding_checkout_support("checkout_terminal_state_unverified")

    if state == "paid_applied":
        if concluded_purchase_explained:
            # Her last purchase settled and the membership it gave has ended:
            # nothing is in doubt, so she starts a new one like anyone else.
            return _onboarding_checkout_none("previous_membership_ended")
        return _onboarding_checkout_support(_GM7_SETTLED_PURCHASE_SUPPORT_REASON)

    return _onboarding_checkout_support("unknown_attempt_state")


async def _resolve_attempt_order_for_projection(
    attempt: Mapping[str, Any],
    *,
    expected_user_id: str,
    conn: Any | None = None,
) -> tuple[Mapping[str, Any] | None, str | None]:
    order_id = _as_string(attempt.get("order_id"))
    if not order_id:
        return None, None

    order = (
        await orders_repo.get_order(order_id, conn=conn) if conn is not None else await orders_repo.get_order(order_id)
    )
    if order is None:
        return None, "attempt_order_missing"

    order_user_id = _as_string(order.get("user_id"))
    if order_user_id != expected_user_id:
        return None, "attempt_order_user_mismatch"

    if (
        str(order.get("order_type") or "").strip().lower() != "subscription"
        or order.get("course_id") is not None
        or order.get("bundle_id") is not None
    ):
        return None, "attempt_order_type_mismatch"

    attempt_checkout_id = _as_string(attempt.get("stripe_checkout_id"))
    order_checkout_id = _as_string(order.get("stripe_checkout_id"))
    if attempt_checkout_id and order_checkout_id and attempt_checkout_id != order_checkout_id:
        return None, "attempt_order_checkout_mismatch"

    attempt_customer_id = _as_string(attempt.get("stripe_customer_id"))
    order_customer_id = _as_string(order.get("stripe_customer_id"))
    if attempt_customer_id and order_customer_id and attempt_customer_id != order_customer_id:
        return None, "attempt_order_customer_mismatch"

    return order, None


def _onboarding_checkout_attempt_launch(
    attempt: Mapping[str, Any],
) -> OnboardingCheckoutLaunchData | None:
    metadata = attempt.get("metadata")
    metadata_mapping = metadata if isinstance(metadata, Mapping) else {}
    client_secret = _as_string(metadata_mapping.get("stripe_client_secret"))
    session_id = _as_string(attempt.get("stripe_checkout_id"))
    order_id = _as_string(attempt.get("order_id"))
    if not client_secret or not session_id or not order_id:
        return None
    return OnboardingCheckoutLaunchData(
        client_secret=client_secret,
        session_id=session_id,
        order_id=order_id,
    )


async def _handle_active_onboarding_checkout_attempt(
    attempt: Mapping[str, Any],
    *,
    expected_email: str,
    expected_user_id: str,
) -> SubscriptionCheckoutResponse:
    attempt_id = _as_string(attempt.get("id"))
    attempt_email = str(attempt.get("email") or "").strip().lower()
    if attempt_email != expected_email:
        if attempt_id:
            await checkout_attempts_repo.mark_attempt_operator_review(
                attempt_id=attempt_id,
                reason="active_attempt_email_mismatch",
                metadata={"expected_email": expected_email},
            )
        raise SubscriptionError(
            "Checkoutförsöket kräver manuell kontroll",
            status_code=409,
        )

    state = str(attempt.get("state") or "").strip().lower()
    if state in OPEN_CHECKOUT_ATTEMPT_STATES:
        membership = await memberships_repo.get_membership(expected_user_id)
        if _is_protected_granted_membership(membership):
            if attempt_id:
                await checkout_attempts_repo.mark_attempt_operator_review(
                    attempt_id=attempt_id,
                    reason="active_granted_membership_before_checkout_resume",
                    metadata={"membership_id": _as_string((membership or {}).get("membership_id"))},
                )
            raise SubscriptionError(
                "Ditt medlemskap är redan ordnat. Fortsätt till appen utan att betala.",
                status_code=409,
            )
        metadata = attempt.get("metadata")
        metadata_mapping = metadata if isinstance(metadata, Mapping) else {}
        client_secret = _as_string(metadata_mapping.get("stripe_client_secret"))
        session_id = _as_string(attempt.get("stripe_checkout_id"))
        order_id = _as_string(attempt.get("order_id"))
        expires_at = _to_datetime(attempt.get("expires_at"))
        if expires_at is None:
            if attempt_id:
                await checkout_attempts_repo.mark_attempt_operator_review(
                    attempt_id=attempt_id,
                    reason="open_attempt_missing_expires_at",
                    metadata={"recovery_action": "resume_checkout"},
                )
            raise SubscriptionError(
                "Checkoutförsöket kräver manuell kontroll",
                status_code=409,
            )
        if expires_at <= datetime.now(timezone.utc):
            if attempt_id:
                await checkout_attempts_repo.mark_attempt_operator_review(
                    attempt_id=attempt_id,
                    reason="open_attempt_expired_without_reconciliation",
                    metadata={"recovery_action": "restart_checkout"},
                )
            raise SubscriptionError(
                "Checkoutförsöket kräver manuell kontroll",
                status_code=409,
            )
        if client_secret and session_id and order_id:
            requested = None
            try:
                interval = SubscriptionInterval(str(attempt.get("interval") or ""))
                context = stripe_mode.resolve_stripe_context()
                price_config = stripe_mode.resolve_membership_price(interval, context)
                requested = _gm7_requested_terms(membership, interval, context, price_config)
            except (ValueError, stripe_mode.StripeConfigurationError):
                pass
            order, ownership_error = await _resolve_attempt_order_for_projection(
                attempt,
                expected_user_id=expected_user_id,
            )
            decision = commercial.compare_checkout(requested=requested, attempt=attempt, order=order)
            if ownership_error or decision.result != commercial.Compatibility.COMPATIBLE:
                raise SubscriptionError("Checkoutförsöket kräver manuell kontroll", status_code=409)
            return SubscriptionCheckoutResponse(
                client_secret=client_secret,
                session_id=session_id,
                order_id=order_id,
            )

        if attempt_id:
            await checkout_attempts_repo.mark_attempt_operator_review(
                attempt_id=attempt_id,
                reason="open_attempt_missing_launch_data",
                metadata={"recovery_action": "resume_checkout"},
            )
        raise SubscriptionError(
            "Checkoutförsöket kräver manuell kontroll",
            status_code=409,
        )

    if state in BLOCKING_CHECKOUT_ATTEMPT_STATES:
        raise SubscriptionError("Checkoutförsöket behandlas redan", status_code=409)

    raise SubscriptionError("Checkoutförsöket har okänt tillstånd", status_code=409)


def _stripe_checkout_create_error_code(exc: Exception) -> str:
    code = _as_string(getattr(exc, "code", None))
    if code:
        return f"stripe_{code}"
    http_status = getattr(exc, "http_status", None)
    if http_status:
        return f"stripe_http_{http_status}"
    return exc.__class__.__name__


def _price_missing_message(
    price_config: stripe_mode.MembershipPriceConfig,
    context: stripe_mode.StripeContext,
) -> str:
    return (
        f"{price_config.env_var} ({price_config.price_id}) är inte tillgängligt i Stripe "
        f"{context.mode.value}-läge för {context.secret_source}"
    )


def _format_invalid_request(exc: stripe.error.InvalidRequestError) -> str:  # type: ignore[attr-defined]
    param = getattr(exc, "param", None)
    if param:
        return f"Stripe-betalningen kunde inte startas. Kontrollera parametern {param}."
    return "Stripe-betalningen kunde inte startas."


def _build_frontend_url(path: str) -> str:
    base = settings.frontend_base_url or "http://localhost:3000"
    base = base.rstrip("/")
    normalized_path = path.lstrip("/")
    return f"{base}/{normalized_path}"


async def _get_or_create_customer(user: Mapping[str, Any]) -> str:
    user_id = str(user["id"])
    customer_id = await stripe_customers_repo.get_customer_id_for_user(user_id)
    if customer_id:
        return customer_id

    stripe_context = stripe_mode.resolve_stripe_context()

    def _create_customer() -> dict[str, Any]:
        return stripe_account_guard.call(
            stripe_context,
            stripe.Customer.create,
            email=user.get("email"),
            name=user.get("display_name"),
            metadata={"user_id": user_id},
        )

    customer = await run_in_threadpool(_create_customer)
    customer_id = customer.get("id")
    if not isinstance(customer_id, str):
        raise SubscriptionError("Kunde inte skapa Stripe-kund", status_code=502)
    await stripe_customers_repo.upsert_customer(user_id, customer_id)
    return customer_id


async def _resolve_membership_subscription_id(
    user_id: str,
    *,
    requested_subscription_id: str | None = None,
) -> str:
    resolution = await _resolve_membership_subscription(
        user_id,
        requested_subscription_id=requested_subscription_id,
    )
    return resolution.subscription_id


async def _resolve_membership_subscription(
    user_id: str,
    *,
    requested_subscription_id: str | None = None,
) -> MembershipSubscriptionResolution:
    membership = await _resolve_stripe_purchase_membership_for_cancel_intent(user_id)

    user_orders = await orders_repo.list_user_orders(user_id, limit=200)
    membership_subscription_id = _as_string(membership.get("provider_subscription_id"))
    for order in user_orders:
        if membership_subscription_id:
            break
        if str(order.get("order_type") or "").lower() != "subscription":
            continue
        subscription_id = _as_string(order.get("stripe_subscription_id"))
        if subscription_id:
            membership_subscription_id = subscription_id
            break
    if not membership_subscription_id:
        raise SubscriptionError(
            "Prenumerationen saknar prenumerations-id i köpunderlaget",
            status_code=400,
        )

    if requested_subscription_id and requested_subscription_id != membership_subscription_id:
        raise SubscriptionError(
            "Angivet prenumerations-id matchar inte ditt konto",
            status_code=403,
        )
    return MembershipSubscriptionResolution(
        membership=membership,
        subscription_id=str(membership_subscription_id),
    )


async def _resolve_stripe_purchase_membership_for_cancel_intent(
    user_id: str,
) -> Mapping[str, Any]:
    membership = await memberships_repo.get_membership(user_id)
    if not membership:
        raise SubscriptionError("Ingen aktiv prenumeration hittades", status_code=404)

    _validate_purchase_membership_provider(
        membership,
        expected_provider="stripe",
    )

    status = str(membership.get("status") or "").strip().lower()
    if status in STRIPE_CANCEL_INTENT_LOCAL_STATUSES:
        return membership
    if membership_status.is_membership_row_active(membership):
        return membership
    raise SubscriptionError("Ingen aktiv prenumeration hittades", status_code=404)


async def _resolve_active_purchase_membership(
    user_id: str,
    *,
    expected_provider: str,
) -> Mapping[str, Any]:
    membership = await memberships_repo.get_membership(user_id)
    if not membership:
        raise SubscriptionError("Ingen aktiv prenumeration hittades", status_code=404)
    source = str(membership.get("source") or "").strip().lower()
    if source != "purchase":
        raise SubscriptionError(
            "Medlemskapet är inte kopplat till en betalningsleverantör",
            status_code=409,
        )
    if not membership_status.is_membership_row_active(membership):
        raise SubscriptionError("Ingen aktiv prenumeration hittades", status_code=404)

    _validate_purchase_membership_provider(
        membership,
        expected_provider=expected_provider,
    )
    return membership


async def _resolve_reactivation_eligible_membership(
    user_id: str,
    *,
    now: datetime,
) -> Mapping[str, Any]:
    membership = await memberships_repo.get_membership(user_id)
    if not membership:
        raise SubscriptionError("Medlemskapet har avslutats", status_code=404)

    _validate_purchase_membership_provider(
        membership,
        expected_provider="stripe",
    )

    status = str(membership.get("status") or "").strip().lower()
    if status == "past_due":
        raise SubscriptionError(
            "Medlemskapet har betalningsproblem och kan inte återaktiveras",
            status_code=409,
        )
    if status not in {"active", "canceled"}:
        raise SubscriptionError(
            "Endast medlemskap som avslutas vid periodens slut kan återaktiveras",
            status_code=409,
        )

    expires_at = _to_datetime(membership.get("expires_at"))
    if expires_at is None or expires_at <= now:
        raise SubscriptionError(
            "Medlemskapet har avslutats och kräver ett nytt köp",
            status_code=409,
        )
    if not membership_status.is_membership_row_active(membership, now=now):
        raise SubscriptionError(
            "Medlemskapet har avslutats och kräver ett nytt köp",
            status_code=409,
        )

    subscription_id = _as_string(membership.get("provider_subscription_id"))
    if not subscription_id:
        raise SubscriptionError(
            "Medlemskapet saknar prenumerations-id för återaktivering",
            status_code=409,
        )
    verified_cancel = await verify_stripe_subscription_cancel_at_period_end(subscription_id)
    if verified_cancel is None:
        raise SubscriptionError(
            "Medlemskapet kan inte återaktiveras förrän avslutningen är bekräftad",
            status_code=409,
        )
    membership_customer_id = _as_string(membership.get("provider_customer_id"))
    verified_customer_id = _as_string(verified_cancel.get("customer_id"))
    if membership_customer_id and verified_customer_id and membership_customer_id != verified_customer_id:
        raise SubscriptionError(
            "Stripe-prenumerationen matchar inte medlemskapet",
            status_code=403,
        )
    return membership


def _validate_purchase_membership_provider(
    membership: Mapping[str, Any],
    *,
    expected_provider: str,
) -> None:
    source = str(membership.get("source") or "").strip().lower()
    if source != "purchase":
        raise SubscriptionError(
            "Medlemskapet är inte kopplat till en betalningsleverantör",
            status_code=409,
        )

    provider = _canonical_membership_provider(membership)
    if expected_provider != "stripe" and not provider:
        raise SubscriptionError(
            "Betalningsleverantören saknas för medlemskapet",
            status_code=409,
        )
    if provider and provider != expected_provider:
        raise SubscriptionError(
            "Betalningsleverantören matchar inte medlemskapet",
            status_code=403,
        )


def _canonical_membership_provider(membership: Mapping[str, Any]) -> str | None:
    provider = str(membership.get("provider") or "").strip().lower()
    if provider in {"stripe", "apple_iap", "google_play_billing"}:
        return provider
    if provider in {"storekit", "ios", "apple"}:
        return "apple_iap"
    if provider in {"google_play", "android", "google"}:
        return "google_play_billing"
    subscription_id = _as_string(membership.get("provider_subscription_id"))
    if subscription_id and subscription_id.startswith("sub_"):
        return "stripe"
    return None


def _cancel_subscription_no_op_reason(subscription: Mapping[str, Any]) -> str | None:
    status = str(subscription.get("status") or "").strip().lower()
    if status == "canceled":
        return "stripe_subscription_already_canceled"
    if bool(subscription.get("cancel_at_period_end")):
        return "stripe_subscription_already_canceling"
    return None


def _normalize_external_cancel_provider(provider: str) -> str:
    normalized = str(provider or "").strip().lower()
    if normalized in {"apple", "apple_iap", "storekit", "ios"}:
        return "apple_iap"
    if normalized in {"google", "google_play", "google_play_billing", "android"}:
        return "google_play_billing"
    raise SubscriptionError("Betalningsleverantören stöds inte", status_code=404)


async def _resolve_membership_purchase_order_for_resolution(
    user_id: str,
    *,
    requested_subscription_id: str | None = None,
) -> dict[str, Any]:
    user_orders = await orders_repo.list_user_orders(user_id, limit=200)
    subscription_orders = [
        order for order in user_orders if str(order.get("order_type") or "").lower() == "subscription"
    ]
    if not subscription_orders:
        raise SubscriptionError(
            "Ingen medlemskapsbeställning hittades",
            status_code=404,
        )

    if requested_subscription_id:
        for order in subscription_orders:
            if _as_string(order.get("stripe_subscription_id")) == requested_subscription_id:
                return order
        raise SubscriptionError(
            "Angivet prenumerations-id matchar inte ditt konto",
            status_code=403,
        )

    for order in subscription_orders:
        if _as_string(order.get("stripe_subscription_id")):
            return order

    raise SubscriptionError(
        "Prenumerationen saknar prenumerations-id i köpunderlaget",
        status_code=400,
    )


async def _resolve_membership_refund_payment_intent(
    order: Mapping[str, Any],
    *,
    requested_payment_intent: str | None = None,
) -> str:
    order_id = str(order["id"])
    if requested_payment_intent:
        payment = await payments_repo.get_payment_for_order_by_reference(
            order_id,
            requested_payment_intent,
            status="paid",
        )
        if not payment:
            raise SubscriptionError(
                "Angiven betalningsreferens tillhör inte medlemskapsköpet",
                status_code=403,
            )
        return requested_payment_intent

    latest_paid_payment = await payments_repo.get_latest_payment_for_order(
        order_id,
        status="paid",
    )
    provider_reference = _as_string((latest_paid_payment or {}).get("provider_reference"))
    if provider_reference:
        return provider_reference

    fallback_payment_intent = _as_string(order.get("stripe_payment_intent"))
    if fallback_payment_intent:
        return fallback_payment_intent

    raise SubscriptionError(
        "Kunde inte fastställa vilken medlemskapsbetalning som ska återbetalas",
        status_code=400,
    )


async def _resolve_checkout_resolution_order(
    *,
    user: Mapping[str, Any],
    session: Mapping[str, Any],
    requested_order_id: str | None,
) -> dict[str, Any]:
    metadata = _metadata_dict(session)
    metadata_order_id = _as_string(metadata.get("order_id"))
    if not metadata_order_id:
        raise SubscriptionError("invalid_request", status_code=400)
    if requested_order_id and requested_order_id != metadata_order_id:
        raise SubscriptionError("invalid_request", status_code=400)

    order = await orders_repo.get_order(metadata_order_id)
    if not order:
        raise SubscriptionError("not_found", status_code=404)

    checkout_id = _as_string(session.get("id"))
    existing_checkout_id = _as_string(order.get("stripe_checkout_id"))
    if existing_checkout_id and checkout_id and existing_checkout_id != checkout_id:
        raise SubscriptionError("invalid_request", status_code=400)

    _validate_membership_order_for_checkout_resolution(order)
    _validate_checkout_resolution_ownership(
        user=user,
        order=order,
        metadata=metadata,
    )
    return order


def _validate_checkout_resolution_ownership(
    *,
    user: Mapping[str, Any],
    order: Mapping[str, Any],
    metadata: Mapping[str, Any],
) -> None:
    order_user_id = _as_string(order.get("user_id"))
    current_user_id = _as_string(user.get("id"))
    metadata_user_id = _as_string(metadata.get("user_id"))
    if metadata_user_id and order_user_id and metadata_user_id != order_user_id:
        raise SubscriptionError("invalid_request", status_code=400)
    if not order_user_id or not current_user_id or order_user_id != current_user_id:
        raise SubscriptionError("ownership_mismatch", status_code=403)


def _validate_membership_order_for_checkout_resolution(
    order: Mapping[str, Any],
) -> None:
    if (
        str(order.get("order_type") or "").strip().lower() != "subscription"
        or order.get("course_id") is not None
        or order.get("bundle_id") is not None
    ):
        raise SubscriptionError("unsupported_checkout_type", status_code=409)


async def _cancel_expired_membership_checkout_order(
    *,
    order: Mapping[str, Any],
    payload: Mapping[str, Any],
    conn: Any = None,
) -> Literal["already_resolved", "canceled", "expired"]:
    order_id = str(order["id"])
    checkout_id = _as_string(payload.get("id"))
    subscription_id = _stripe_reference_id(payload.get("subscription"))
    customer_id = _stripe_reference_id(payload.get("customer"))

    async with _gm7_connection_scope(conn) as conn:
        async with conn.transaction():
            locked_order = await orders_repo.get_order_for_update(order_id, conn=conn)
            if locked_order is None:
                raise SubscriptionError("not_found", status_code=404)
            _validate_membership_order_for_checkout_resolution(locked_order)
            status_value = str(locked_order.get("status") or "").strip().lower()
            if status_value == "paid":
                return "already_resolved"
            if status_value == "canceled":
                return "canceled"

            canceled_order = await orders_repo.mark_membership_order_canceled(
                order_id,
                checkout_id=checkout_id,
                subscription_id=subscription_id,
                customer_id=customer_id,
                conn=conn,
            )
            if canceled_order is None:
                raise SubscriptionError("invalid_request", status_code=400)
            await membership_support_repo.insert_billing_log(
                user_id=str(locked_order["user_id"]),
                step="membership_checkout_expired",
                info={
                    "order_id": order_id,
                    "session_id": checkout_id,
                    "subscription_id": subscription_id,
                },
                conn=conn,
            )
            return "expired"


def _session_amount_fields(
    session: Mapping[str, Any],
) -> tuple[int | None, str | None]:
    """Read amount and currency for a successful resolution from the retrieved Stripe session."""
    raw_amount = session.get("amount_total")
    amount_total = raw_amount if isinstance(raw_amount, int) and not isinstance(raw_amount, bool) else None
    raw_currency = session.get("currency")
    currency = raw_currency.strip().lower() if isinstance(raw_currency, str) and raw_currency.strip() else None
    return amount_total, currency


def _pending_resolution_response(
    session_id: str,
    order_id: str,
) -> ResolveCheckoutSessionResponse:
    return ResolveCheckoutSessionResponse(
        resolution_status="pending",
        session_id=session_id,
        order_id=order_id,
        retry_after_ms=CHECKOUT_RESOLUTION_RETRY_AFTER_MS,
    )


async def _membership_checkout_effect_applied(
    *,
    order: Mapping[str, Any],
    payload: Mapping[str, Any],
) -> bool:
    if str(order.get("status") or "").strip().lower() != "paid":
        return False

    paid_payment = await payments_repo.get_latest_payment_for_order(
        str(order["id"]),
        status="paid",
    )
    if paid_payment is None:
        return False

    membership = await memberships_repo.get_membership(str(order["user_id"]))
    if membership_tier_from_row(membership) != "paid":
        return False
    if str((membership or {}).get("status") or "").strip().lower() != "active":
        return False

    subscription_id = _stripe_reference_id(payload.get("subscription")) or _as_string(
        order.get("stripe_subscription_id")
    )
    if subscription_id:
        membership_subscription_id = _as_string((membership or {}).get("provider_subscription_id"))
        if membership_subscription_id != subscription_id:
            return False

    if _membership_flow(order=order, payload=payload) == MEMBERSHIP_FLOW_REACTIVATION:
        target_access_end = _reactivation_access_ends_at(
            order=order,
            payload=payload,
        )
        current_access_end = _to_datetime((membership or {}).get("expires_at"))
        if target_access_end is None or current_access_end is None:
            return False
        if current_access_end < target_access_end:
            return False

    return True


async def _resolve_membership_order(
    *,
    metadata: Mapping[str, Any] | None = None,
    subscription_id: str | None = None,
    checkout_id: str | None = None,
    payment_intent_id: str | None = None,
    conn: Any = None,
) -> dict[str, Any]:
    kwargs = {"conn": conn} if conn is not None else {}
    order_id = None
    if isinstance(metadata, Mapping):
        raw_order_id = metadata.get("order_id")
        if isinstance(raw_order_id, str) and raw_order_id.strip():
            order_id = raw_order_id.strip()

    order = None
    if order_id:
        order = await orders_repo.get_order(order_id, **kwargs)
    if not order and subscription_id:
        if conn is None:
            order = await orders_repo.get_order_by_subscription_id(subscription_id)
        else:
            candidates = await checkout_attempts_repo.find_attempts_by_provider_references(
                subscription_id=subscription_id,
                conn=conn,
            )
            if len(candidates) == 1:
                order = await orders_repo.get_order(candidates[0]["order_id"], conn=conn)
    if not order and checkout_id:
        order = await orders_repo.get_order_by_checkout_id(checkout_id, **kwargs)
    if not order and payment_intent_id:
        order = await orders_repo.get_order_by_payment_intent(payment_intent_id, **kwargs)
    if not order:
        raise SubscriptionError(
            "Medlemskapsbekräftelsen kunde inte hitta beställningen",
            status_code=500,
        )
    return order


def _validate_membership_session_user(
    *,
    metadata: Mapping[str, Any],
    order: Mapping[str, Any],
) -> None:
    metadata_user_id = _as_string(metadata.get("user_id"))
    order_user_id = _as_string(order.get("user_id"))
    if not order_user_id:
        raise SubscriptionError(
            "Medlemskapsbekräftelsen saknar användarkoppling",
            status_code=500,
        )
    if metadata_user_id and metadata_user_id != order_user_id:
        raise SubscriptionError(
            "Medlemskapsbekräftelsen matchar inte beställningens användare",
            status_code=500,
        )


async def _resolve_membership_order_from_invoice(
    payload: Mapping[str, Any],
    *,
    conn: Any = None,
) -> dict[str, Any]:
    kwargs = {"conn": conn} if conn is not None else {}
    return await _resolve_membership_order(
        metadata=_metadata_dict(payload),
        subscription_id=_invoice_subscription_id(payload),
        payment_intent_id=_as_string(payload.get("payment_intent")),
        **kwargs,
    )


async def _sync_membership_order_references(
    payload: Mapping[str, Any],
    *,
    conn: Any = None,
) -> dict[str, Any]:
    kwargs = {"conn": conn} if conn is not None else {}
    order = await _resolve_membership_order(
        metadata=_metadata_dict(payload),
        subscription_id=_as_string(payload.get("id")),
        **kwargs,
    )
    updated_order = await orders_repo.set_order_checkout_reference(
        order_id=order["id"],
        checkout_id=None,
        payment_intent=None,
        subscription_id=_as_string(payload.get("id")),
        customer_id=_as_string(payload.get("customer")),
        **kwargs,
    )
    if updated_order is None:
        raise SubscriptionError(
            "Medlemskapsbeställningen kunde inte uppdateras med prenumerationsreferenser",
            status_code=500,
        )
    return updated_order


async def _ignore_stale_membership_subscription_event(
    order: Mapping[str, Any],
    *,
    subscription_id: str | None,
    event_step: str,
    conn: Any = None,
) -> bool:
    kwargs = {"conn": conn} if conn is not None else {}
    normalized_subscription_id = _as_string(subscription_id)
    if not normalized_subscription_id:
        return False
    if _membership_flow(order=order) == MEMBERSHIP_FLOW_REACTIVATION:
        return False

    membership = await memberships_repo.get_membership(str(order["user_id"]), **kwargs)
    if not membership or _canonical_membership_provider(membership) != "stripe":
        return False

    current_subscription_id = _as_string(membership.get("provider_subscription_id"))
    if not current_subscription_id or current_subscription_id == normalized_subscription_id:
        return False

    await membership_support_repo.insert_billing_log(
        user_id=str(order["user_id"]),
        step=f"{event_step}_ignored_stale_subscription",
        info={
            "order_id": str(order["id"]),
            "event_subscription_id": normalized_subscription_id,
            "current_subscription_id": current_subscription_id,
        },
        **kwargs,
    )
    return True


async def _apply_membership_state(
    order: Mapping[str, Any],
    *,
    status: str,
    effective_at: datetime | None,
    expires_at: datetime | None,
    canceled_at: datetime | None,
    ended_at: datetime | None,
    step: str,
    info: dict[str, Any],
    conn: Any = None,
) -> None:
    kwargs = {"conn": conn} if conn is not None else {}
    user_id = str(order["user_id"])
    _, _ = await _write_payment_membership_state(
        user_id,
        status=status,
        effective_at=effective_at,
        expires_at=expires_at,
        canceled_at=canceled_at,
        ended_at=ended_at,
        provider="stripe",
        provider_customer_id=_as_string(order.get("stripe_customer_id")),
        provider_subscription_id=_as_string(order.get("stripe_subscription_id")),
        **kwargs,
    )
    log_info = dict(info)
    await membership_support_repo.insert_billing_log(
        user_id=user_id,
        step=step,
        info=log_info,
        **kwargs,
    )
    if conn is None:
        await sync_onboarding_state(user_id)


async def _write_payment_membership_state(
    user_id: str,
    *,
    status: str,
    effective_at: datetime | None,
    expires_at: datetime | None,
    canceled_at: datetime | None,
    ended_at: datetime | None,
    provider: str | None = None,
    provider_customer_id: str | None = None,
    provider_subscription_id: str | None = None,
    allow_downgrade: bool = False,
    conn: Any = None,
) -> tuple[Mapping[str, Any] | None, bool]:
    kwargs = {"conn": conn} if conn is not None else {}
    existing_membership = await memberships_repo.get_membership(user_id, **kwargs)
    if provider == "stripe" and _is_protected_granted_membership(existing_membership):
        await membership_support_repo.insert_billing_log(
            user_id=user_id,
            step="membership_provider_transition_refused",
            info={"reason": "active_granted_membership", "incoming_subscription_id": provider_subscription_id},
            **kwargs,
        )
        return existing_membership, False
    membership = await memberships_repo.upsert_membership_record(
        user_id,
        allow_downgrade=allow_downgrade,
        status=status,
        effective_at=effective_at if effective_at is not None else (existing_membership or {}).get("effective_at"),
        expires_at=expires_at,
        canceled_at=canceled_at,
        ended_at=ended_at,
        source="purchase",
        provider=provider if provider is not None else (existing_membership or {}).get("provider"),
        provider_customer_id=provider_customer_id
        if provider_customer_id is not None
        else (existing_membership or {}).get("provider_customer_id"),
        provider_subscription_id=provider_subscription_id
        if provider_subscription_id is not None
        else (existing_membership or {}).get("provider_subscription_id"),
        **kwargs,
    )
    applied = bool(
        membership
        and membership.get("source") == "purchase"
        and (provider_subscription_id is None or membership.get("provider_subscription_id") == provider_subscription_id)
    )
    return membership, applied


def _canonical_status_from_subscription_payload(payload: Mapping[str, Any]) -> str:
    now = datetime.now(timezone.utc)
    status_value = str(payload.get("status") or "").strip().lower()
    expires_at = _subscription_expires_at(payload)

    if status_value in {"past_due", "unpaid"}:
        return "past_due"
    if status_value in {"incomplete", "incomplete_expired"}:
        return "inactive"
    if bool(payload.get("cancel_at_period_end")):
        return "canceled"
    if status_value == "canceled":
        if expires_at and expires_at > now:
            return "canceled"
        return "expired"
    if expires_at and expires_at <= now and status_value not in {"active"}:
        return "expired"
    if status_value in {"active", "trialing"}:
        return "active"
    return "inactive"


def _subscription_item_current_period_end(
    payload: Mapping[str, Any],
) -> datetime | None:
    items = payload.get("items")
    data = items.get("data") if isinstance(items, Mapping) else None
    if not isinstance(data, list):
        return None
    period_ends = [_to_datetime(item.get("current_period_end")) for item in data if isinstance(item, Mapping)]
    candidates = [value for value in period_ends if value is not None]
    if not candidates:
        return None
    return max(candidates)


def _subscription_item_current_period_start(
    payload: Mapping[str, Any],
) -> datetime | None:
    items = payload.get("items")
    data = items.get("data") if isinstance(items, Mapping) else None
    if not isinstance(data, list):
        return None
    period_starts = [_to_datetime(item.get("current_period_start")) for item in data if isinstance(item, Mapping)]
    candidates = [value for value in period_starts if value is not None]
    if not candidates:
        return None
    return min(candidates)


def _subscription_expires_at(payload: Mapping[str, Any]) -> datetime | None:
    return _subscription_item_current_period_end(payload) or _to_datetime(
        payload.get("current_period_end")
        or payload.get("trial_end")
        or payload.get("cancel_at")
        or payload.get("ended_at")
    )


def _subscription_is_trialing(payload: Mapping[str, Any]) -> bool:
    return str(payload.get("status") or "").strip().lower() == "trialing"


def _subscription_canceled_at(payload: Mapping[str, Any]) -> datetime | None:
    return _to_datetime(payload.get("canceled_at") or payload.get("cancel_at"))


def _subscription_ended_at(payload: Mapping[str, Any]) -> datetime | None:
    return _to_datetime(payload.get("ended_at"))


def _extract_period(payload: Mapping[str, Any]) -> dict[str, datetime | None]:
    lines = payload.get("lines", {})
    data = lines.get("data") if isinstance(lines, Mapping) else None
    if isinstance(data, list) and data:
        period = data[0].get("period") or {}
        start = _to_datetime(period.get("start"))
        end = _to_datetime(period.get("end"))
        return {"start": start, "end": end}
    return {"start": None, "end": None}


def _invoice_subscription_id(payload: Mapping[str, Any]) -> str | None:
    direct = _as_string(payload.get("subscription"))
    if direct:
        return direct

    parent = payload.get("parent")
    if isinstance(parent, Mapping):
        subscription_details = parent.get("subscription_details")
        if isinstance(subscription_details, Mapping):
            nested = _as_string(subscription_details.get("subscription"))
            if nested:
                return nested

    lines = payload.get("lines")
    data = lines.get("data") if isinstance(lines, Mapping) else None
    if isinstance(data, list):
        for line in data:
            if not isinstance(line, Mapping):
                continue
            line_parent = line.get("parent")
            if not isinstance(line_parent, Mapping):
                continue
            item_details = line_parent.get("subscription_item_details")
            if isinstance(item_details, Mapping):
                nested = _as_string(item_details.get("subscription"))
                if nested:
                    return nested
    return None


def _metadata_dict(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    metadata = payload.get("metadata")
    if isinstance(metadata, Mapping):
        return metadata
    subscription_details = payload.get("subscription_details")
    if isinstance(subscription_details, Mapping):
        subscription_metadata = subscription_details.get("metadata")
        if isinstance(subscription_metadata, Mapping):
            return subscription_metadata
    parent = payload.get("parent")
    if isinstance(parent, Mapping):
        parent_subscription_details = parent.get("subscription_details")
        if isinstance(parent_subscription_details, Mapping):
            parent_metadata = parent_subscription_details.get("metadata")
            if isinstance(parent_metadata, Mapping):
                return parent_metadata
    return {}


def _order_metadata_dict(order: Mapping[str, Any]) -> Mapping[str, Any]:
    metadata = order.get("metadata")
    return metadata if isinstance(metadata, Mapping) else {}


def _membership_flow(
    *,
    order: Mapping[str, Any] | None = None,
    payload: Mapping[str, Any] | None = None,
) -> str | None:
    for metadata in (
        _metadata_dict(payload or {}) if payload is not None else {},
        _order_metadata_dict(order or {}) if order is not None else {},
    ):
        flow = str(metadata.get("membership_flow") or "").strip().lower()
        if flow:
            return flow
    return None


def _has_acquisition_intent_metadata(
    *,
    order: Mapping[str, Any] | None = None,
    payload: Mapping[str, Any] | None = None,
) -> bool:
    for metadata in (
        _metadata_dict(payload or {}) if payload is not None else {},
        _order_metadata_dict(order or {}) if order is not None else {},
    ):
        if str(metadata.get("acquisition_intent_id") or "").strip():
            return True
    return False


def _reactivation_access_ends_at(
    *,
    order: Mapping[str, Any] | None = None,
    payload: Mapping[str, Any] | None = None,
) -> datetime | None:
    for metadata in (
        _metadata_dict(payload or {}) if payload is not None else {},
        _order_metadata_dict(order or {}) if order is not None else {},
    ):
        access_ends_at = _to_datetime(metadata.get("reactivation_access_ends_at"))
        if access_ends_at is not None:
            return access_ends_at
    return None


def _max_datetime(*values: datetime | None) -> datetime | None:
    concrete = [value for value in values if value is not None]
    if not concrete:
        return None
    return max(concrete)


def _reactivation_membership_update_required(
    membership: Mapping[str, Any] | None,
    *,
    target_access_ends_at: datetime,
    subscription_id: str | None,
) -> bool:
    if membership is None:
        return True
    if str(membership.get("status") or "").strip().lower() != "active":
        return True
    if membership.get("canceled_at") is not None or membership.get("ended_at") is not None:
        return True
    if subscription_id:
        current_subscription_id = _as_string(membership.get("provider_subscription_id"))
        if current_subscription_id != subscription_id:
            return True
    current_access_ends_at = _to_datetime(membership.get("expires_at"))
    return current_access_ends_at is None or current_access_ends_at < target_access_ends_at


def _expanded_subscription_payload(
    payload: Mapping[str, Any],
) -> Mapping[str, Any] | None:
    subscription = payload.get("subscription")
    return subscription if isinstance(subscription, Mapping) else None


def _subscription_is_active_or_trialing(
    payload: Mapping[str, Any] | None,
) -> bool:
    if payload is None:
        return False
    return str(payload.get("status") or "").strip().lower() in {"active", "trialing"}


def _plain_mapping(value: Any) -> Mapping[str, Any]:
    if hasattr(value, "to_dict_recursive"):
        value = value.to_dict_recursive()
    if not isinstance(value, Mapping):
        raise SubscriptionError("stripe_unavailable", status_code=503)
    return {str(key): _plain_value(child) for key, child in value.items()}


def _plain_value(value: Any) -> Any:
    if hasattr(value, "to_dict_recursive"):
        value = value.to_dict_recursive()
    if isinstance(value, Mapping):
        return {str(key): _plain_value(child) for key, child in value.items()}
    if isinstance(value, list):
        return [_plain_value(child) for child in value]
    return value


def _stripe_reference_id(value: Any) -> str | None:
    if isinstance(value, Mapping):
        return _as_string(value.get("id"))
    return _as_string(value)


def _as_string(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return str(value)


def _to_datetime(value: Any) -> datetime | None:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return None


def _required_datetime(value: Any, detail: str) -> datetime:
    resolved = _to_datetime(value)
    if resolved is None:
        raise SubscriptionError(detail, status_code=409)
    return resolved


class FinancialEventDisposition(str, Enum):
    NOT_APPLICABLE = "NOT_APPLICABLE"
    OBSERVED_BLOCKING = "OBSERVED_BLOCKING"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"
    CORRELATION_UNPROVEN = "CORRELATION_UNPROVEN"


@dataclass
class _GM7FinancialEventContext:
    conn: Any
    attempt: Mapping[str, Any]
    order: Mapping[str, Any]
    event_type: str
    event_id: str
    handled: bool = False
    legacy_checkout_refusal: bool = False
    sync_required: bool = False
    acquisition_required: bool = False
    disposition: FinancialEventDisposition = FinancialEventDisposition.OBSERVED_BLOCKING


_GM7_FINANCIAL_EVENT_TYPES = frozenset(
    {
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
        "checkout.session.expired",
        "customer.subscription.created",
        "customer.subscription.updated",
        "customer.subscription.deleted",
        "invoice.paid",
        "invoice.payment_succeeded",
        "invoice.payment_failed",
        "payment_intent.succeeded",
        "invoice_payment.paid",
        "charge.refunded",
        "payment_intent.canceled",
    }
)
_GM7_EVIDENCE_ONLY_EVENTS = frozenset(
    {
        "payment_intent.succeeded",
        "invoice_payment.paid",
        "charge.refunded",
        "payment_intent.canceled",
    }
)


def _gm7_event_references(event_type: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    metadata = _metadata_dict(payload)
    order_id = _as_string(metadata.get("order_id"))
    if order_id:
        try:
            order_id = str(UUID(order_id))
        except ValueError:
            order_id = None
    return {
        "order_id": order_id,
        "checkout_id": _as_string(payload.get("id")) if event_type.startswith("checkout.session.") else None,
        "subscription_id": _as_string(payload.get("id"))
        if event_type.startswith("customer.subscription.")
        else _invoice_subscription_id(payload)
        if event_type.startswith("invoice.")
        else _stripe_reference_id(payload.get("subscription")),
        "payment_intent_id": _as_string(payload.get("id"))
        if event_type.startswith("payment_intent.")
        else _stripe_reference_id(payload.get("payment_intent")),
        "invoice_id": _as_string(payload.get("id"))
        if event_type.startswith("invoice.")
        else _stripe_reference_id(payload.get("invoice")),
    }


def _gm7_event_correlation_proven(
    attempt: Mapping[str, Any],
    order: Mapping[str, Any],
    payload: Mapping[str, Any],
    references: Mapping[str, Any],
    payments: list[Mapping[str, Any]],
) -> bool:
    if str(attempt.get("order_id")) != str(order.get("id")):
        return False
    if str(attempt.get("user_id")) != str(order.get("user_id")):
        return False
    customer = _stripe_reference_id(payload.get("customer"))
    expected_customer = _as_string(attempt.get("stripe_customer_id"))
    if customer and customer != expected_customer:
        return False
    if _as_string(order.get("stripe_customer_id")) != expected_customer:
        return False
    metadata = _metadata_dict(payload)
    for key, expected in (
        ("user_id", attempt.get("user_id")),
        ("order_id", order.get("id")),
        ("checkout_attempt_id", attempt.get("id")),
    ):
        value = _as_string(metadata.get(key))
        if value and value != str(expected):
            return False
    mode = _metadata_dict(attempt).get("stripe_mode")
    if isinstance(payload.get("livemode"), bool) and mode in {"test", "live"}:
        if payload["livemode"] != (mode == "live"):
            return False
    checkout = references.get("checkout_id")
    subscription = references.get("subscription_id")
    stored_subscription = _as_string(order.get("stripe_subscription_id"))
    intent = references.get("payment_intent_id")
    # Every already-bound reference must agree, including references carried
    # alongside a matching checkout id. Renewals may have a new payment intent.
    if checkout and checkout != _as_string(attempt.get("stripe_checkout_id")):
        return False
    if subscription and stored_subscription and subscription != stored_subscription:
        return False
    if (
        checkout
        and intent
        and order.get("stripe_payment_intent")
        and intent != _as_string(order.get("stripe_payment_intent"))
    ):
        return False
    if checkout:
        return True
    if subscription and stored_subscription:
        return True
    if intent and intent == _as_string(order.get("stripe_payment_intent")):
        return True
    invoice = references.get("invoice_id")
    if invoice and any(
        str(payment.get("order_id")) == str(order["id"])
        and _metadata_dict(payment).get("provider_invoice_id") == invoice
        for payment in payments
    ):
        return True
    # Returned backend correlation tags are corroborated by the canonical
    # attempt/order/customer/session binding; a latest-order guess is never used.
    return bool(
        customer
        and expected_customer
        and attempt.get("stripe_checkout_id")
        and all(
            _as_string(metadata.get(key)) == str(expected)
            for key, expected in (
                ("user_id", attempt.get("user_id")),
                ("order_id", order.get("id")),
                ("checkout_attempt_id", attempt.get("id")),
            )
        )
    )


@asynccontextmanager
async def _gm7_financial_event_transaction(
    event_type: str,
    payload: Mapping[str, Any],
    *,
    provider_event_id: str | None = None,
):
    if event_type not in _GM7_FINANCIAL_EVENT_TYPES:
        yield None
        return
    references = _gm7_event_references(event_type, payload)
    if not any(references.values()):
        yield None
        return
    candidates = await checkout_attempts_repo.find_attempts_by_provider_references(**references)
    candidates = [
        row
        for row in candidates
        if row.get("product_key") == ORDINARY_MEMBERSHIP_PRODUCT_KEY
        and row.get("runtime_channel") == ORDINARY_MEMBERSHIP_RUNTIME_CHANNEL
    ]
    if not candidates:
        yield None
        return
    event_id = provider_event_id or payments_repo.current_provider_event_id()
    if not event_id:
        raise SubscriptionError("Betalningshändelsen saknar identitet", status_code=409)
    users = {str(row["user_id"]) for row in candidates}
    if len(users) != 1:
        # Preserve the ambiguous event without choosing or mutating either
        # subject. The ingress retains the original event after this handoff.
        await membership_support_repo.insert_billing_log(
            user_id=None,
            step="gm7_financial_event_ambiguous",
            info={
                "version": 1,
                "event_id": event_id,
                "event_type": event_type,
                "attempt_ids": sorted(str(row["id"]) for row in candidates),
                "subject_ids": sorted(users),
                "references": references,
                "requires_operator_review": True,
                "provider_action": "none",
            },
        )
        yield _GM7FinancialEventContext(
            None,
            {},
            {},
            event_type,
            event_id,
            handled=True,
            disposition=FinancialEventDisposition.CORRELATION_UNPROVEN,
        )
        return
    user_id = next(iter(users))
    async with membership_support_repo.membership_grant_transaction(user_id) as conn:
        snapshot = await checkout_attempts_repo.get_ordinary_purchase_snapshot(
            user_id,
            conn=conn,
            for_update=True,
        )
        candidate_ids = {str(row["id"]) for row in candidates}
        attempts = [row for row in snapshot["attempts"] if str(row["id"]) in candidate_ids]
        orders = {str(row["id"]): row for row in snapshot["orders"]}
        if not attempts:
            raise SubscriptionError("Checkoutkopplingen ändrades under behandlingen", status_code=409)
        if len(attempts) != 1:
            for attempt in attempts:
                await checkout_attempts_repo.append_ordinary_attempt_evidence(
                    str(attempt["id"]),
                    {"gm7_reconciliation_required": True},
                    conn=conn,
                )
            await membership_support_repo.insert_billing_log(
                user_id=user_id,
                step="gm7_financial_event_ambiguous",
                info={
                    "version": 1,
                    "event_id": event_id,
                    "event_type": event_type,
                    "attempt_ids": sorted(candidate_ids),
                    "references": references,
                },
                conn=conn,
            )
            yield _GM7FinancialEventContext(
                conn,
                attempts[0],
                orders.get(str(attempts[0].get("order_id")), {"user_id": user_id}),
                event_type,
                event_id,
                handled=True,
                disposition=FinancialEventDisposition.CORRELATION_UNPROVEN,
            )
            return
        attempt = attempts[0]
        order = orders.get(str(attempt.get("order_id")))
        if order is None:
            raise SubscriptionError("Checkoutförsöket saknar giltig orderkoppling", status_code=409)
        proven = _gm7_event_correlation_proven(attempt, order, payload, references, snapshot["payments"])
        customer_mapping = snapshot.get("customer_mapping")
        if customer_mapping and _as_string(customer_mapping.get("customer_id")) != _as_string(
            attempt.get("stripe_customer_id")
        ):
            proven = False
        state = str(attempt.get("state") or "")
        metadata = _metadata_dict(attempt)
        membership = await memberships_repo.get_membership(user_id, conn=conn)
        current_subscription = _as_string((membership or {}).get("provider_subscription_id"))
        incoming_subscription = references.get("subscription_id")
        replaced = bool(attempt.get("superseded_by_attempt_id")) or state == "superseded"
        uncertain_terminal = state in {"expired", "canceled", "operator_review", "create_failed"}
        financial = event_type != "checkout.session.expired"
        canonical_renewal = bool(
            incoming_subscription
            and incoming_subscription == current_subscription
            and str(order.get("status")) == "paid"
            and not replaced
            and not metadata.get("gm7_replacement")
            and event_type.startswith(("customer.subscription.", "invoice."))
            and any(
                str(payment.get("order_id")) == str(order["id"]) and payment.get("status") == "paid"
                for payment in snapshot["payments"]
            )
        )
        second_subscription = bool(
            incoming_subscription
            and current_subscription
            and incoming_subscription != current_subscription
            and membership_status.is_membership_row_active(membership)
        )
        legacy_checkout_refusal = bool(
            proven
            and second_subscription
            and not uncertain_terminal
            and event_type in {"checkout.session.completed", "checkout.session.async_payment_succeeded"}
            and not any(
                row.get("superseded_by_attempt_id")
                or row.get("state") == "superseded"
                or _metadata_dict(row).get("gm7_replacement")
                or _metadata_dict(row).get("gm7_reconciliation_required")
                for row in snapshot["attempts"]
            )
        )
        reconcile = (
            not proven
            or bool(metadata.get("gm7_reconciliation_required"))
            or bool(
                financial
                and (replaced or (uncertain_terminal and not canonical_renewal) or metadata.get("gm7_replacement"))
            )
            or (second_subscription and not legacy_checkout_refusal)
            or event_type in {"charge.refunded", "payment_intent.canceled"}
        )
        observation = {
            "version": 1,
            "provider": "stripe",
            "event_id": event_id,
            "event_type": event_type,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "subject_id": user_id,
            "attempt_id": str(attempt["id"]),
            "order_id": str(order["id"]),
            "references": references,
            "correlation_proven": proven,
            "status": _as_string(payload.get("status")),
            "payment_status": _as_string(payload.get("payment_status")),
            "evidence_fingerprint": hashlib.sha256(
                json.dumps(
                    {"type": event_type, "object": dict(payload)},
                    sort_keys=True,
                    separators=(",", ":"),
                    default=str,
                ).encode("utf-8")
            ).hexdigest(),
        }
        previous_events = metadata.get("gm7_financial_events")
        previous_items = previous_events.get("items", []) if isinstance(previous_events, Mapping) else []
        previous = next(
            (
                item
                for item in previous_items
                if isinstance(item, Mapping) and item.get("provider") == "stripe" and item.get("event_id") == event_id
            ),
            None,
        )
        if previous is not None:
            observation["observed_at"] = previous.get("observed_at")
        collision = previous is not None and previous.get("evidence_fingerprint") != observation["evidence_fingerprint"]
        reconcile = reconcile or collision
        patch: dict[str, Any] = {"gm7_financial_events": {"version": 1, "items": [observation]}}
        if reconcile:
            patch["gm7_reconciliation_required"] = True
        updated = await checkout_attempts_repo.append_ordinary_attempt_evidence(
            str(attempt["id"]),
            patch,
            conn=conn,
        )
        if updated is None:
            raise SubscriptionError("Checkoutbeviset kunde inte bevaras", status_code=409)
        context = _GM7FinancialEventContext(conn, updated, order, event_type, event_id)
        context.legacy_checkout_refusal = legacy_checkout_refusal and not reconcile
        if proven and not collision and financial:
            # A predecessor can complete before its subscription/payment intent
            # has ever been returned locally. Retain those corroborated bindings
            # so later invoice-only events resolve the same canonical order.
            bound_order = await orders_repo.set_order_checkout_reference(
                order_id=str(order["id"]),
                checkout_id=references.get("checkout_id"),
                payment_intent=references.get("payment_intent_id") if not order.get("stripe_payment_intent") else None,
                subscription_id=references.get("subscription_id"),
                customer_id=_stripe_reference_id(payload.get("customer")),
                conn=conn,
            )
            if bound_order is None:
                raise SubscriptionError("Checkoutkopplingen kunde inte bevaras", status_code=409)
            context.order = bound_order
        if reconcile:
            context.handled = True
            context.disposition = (
                FinancialEventDisposition.RECONCILIATION_REQUIRED
                if proven and not collision
                else FinancialEventDisposition.CORRELATION_UNPROVEN
            )
            if proven and not collision:
                await _gm7_record_reconciliation_payment(context, payload)
            if previous is None:
                await membership_support_repo.insert_billing_log(
                    user_id=user_id,
                    step="gm7_checkout_payment_reconciliation_required",
                    info={**observation, "requires_operator_review": True, "provider_action": "none"},
                    conn=conn,
                )
        elif event_type in _GM7_EVIDENCE_ONLY_EVENTS:
            context.handled = True
        if (
            financial
            and not reconcile
            and not replaced
            and not uncertain_terminal
            and state in {"creating", "open", "creation_unknown"}
        ):
            updated = await checkout_attempts_repo.mark_attempt_settlement_pending(
                attempt_id=str(attempt["id"]),
                conn=conn,
            )
            if updated is not None:
                context.attempt = updated
        if event_type == "checkout.session.completed" and payload.get("payment_status") == "unpaid":
            context.handled = True
            context.legacy_checkout_refusal = False
        if event_type == "checkout.session.expired" and (replaced or metadata.get("gm7_replacement")):
            context.handled = True
        with payments_repo.provider_event_scope(event_id):
            yield context


async def observe_ordinary_checkout_financial_event(
    event_type: str,
    payload: Mapping[str, Any],
    *,
    provider_event_id: str | None = None,
) -> FinancialEventDisposition:
    async with _gm7_financial_event_transaction(
        event_type,
        payload,
        provider_event_id=provider_event_id,
    ) as context:
        if context is None:
            return FinancialEventDisposition.NOT_APPLICABLE
        return context.disposition


async def _gm7_record_reconciliation_payment(
    context: _GM7FinancialEventContext,
    payload: Mapping[str, Any],
) -> None:
    invoice = context.event_type in {"invoice.paid", "invoice.payment_succeeded"}
    failed_invoice = context.event_type == "invoice.payment_failed"
    checkout = context.event_type in {"checkout.session.completed", "checkout.session.async_payment_succeeded"}
    if not invoice and not checkout and not failed_invoice:
        return
    if (
        checkout
        and context.event_type == "checkout.session.completed"
        and payload.get("payment_status") not in {"paid", "no_payment_required"}
    ):
        return
    amount = (
        payload.get("amount_due")
        if failed_invoice
        else payload.get("amount_paid")
        if invoice
        else payload.get("amount_total")
    )
    currency = _as_string(payload.get("currency"))
    reference = _stripe_reference_id(payload.get("payment_intent")) or _as_string(payload.get("id"))
    if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0 or not currency or not reference:
        return
    order_id = str(context.order["id"])
    status_value = "failed" if failed_invoice else "paid"
    if not failed_invoice:
        await payments_repo.mark_order_paid(order_id, conn=context.conn)
    existing = await payments_repo.get_payment_for_order_by_reference(
        order_id,
        reference,
        status=status_value,
        conn=context.conn,
    )
    if existing is None:
        await payments_repo.record_payment(
            order_id=order_id,
            provider="stripe",
            provider_reference=reference,
            provider_event_id=context.event_id,
            status=status_value,
            amount_cents=amount,
            currency=currency.lower(),
            metadata={"event": context.event_type, "gm7_reconciliation_required": True},
            payload=dict(payload),
            conn=context.conn,
        )


@asynccontextmanager
async def _gm7_connection_scope(conn: Any = None):
    if conn is not None:
        yield conn
    else:
        async with pool.connection() as owned_conn:
            yield owned_conn


async def _gm7_apply_membership_state(
    order: Mapping[str, Any],
    *,
    gm7_context: Any = None,
    **state: Any,
) -> None:
    if gm7_context is not None:
        state["conn"] = gm7_context.conn
    await _apply_membership_state(order, **state)
    if gm7_context is not None:
        gm7_context.sync_required = True


async def _gm7_after_event_commit(context: _GM7FinancialEventContext | None) -> None:
    if context is None:
        return
    if context.sync_required:
        await sync_onboarding_state(str(context.order["user_id"]))
    if context.acquisition_required:
        await acquisition_intent_service.mark_membership_active_by_order(
            order_id=str(context.order["id"]),
            user_id=str(context.order["user_id"]),
        )


async def _gm7_preserve_superseded_attempt_event(
    attempt: Mapping[str, Any],
    payload: Mapping[str, Any],
    *,
    reason: str,
    conn: Any = None,
) -> None:
    """Legacy direct handlers retain the predecessor and never clear its FK."""
    if conn is None:
        async with membership_support_repo.membership_grant_transaction(str(attempt["user_id"])) as owned_conn:
            await _gm7_preserve_superseded_attempt_event(attempt, payload, reason=reason, conn=owned_conn)
        return
    await checkout_attempts_repo.append_ordinary_attempt_evidence(
        str(attempt["id"]),
        {"gm7_reconciliation_required": True},
        conn=conn,
    )
    await membership_support_repo.insert_billing_log(
        user_id=str(attempt["user_id"]),
        step="gm7_checkout_payment_reconciliation_required",
        info={
            "version": 1,
            "attempt_id": str(attempt["id"]),
            "reason": reason,
            "superseded_by_attempt_id": str(attempt.get("superseded_by_attempt_id") or ""),
            "event_id": payments_repo.current_provider_event_id(),
            "references": _checkout_attempt_event_metadata(payload),
            "requires_operator_review": True,
            "provider_action": "none",
        },
        conn=conn,
    )


def _gm7_terminal_claim(attempt):
    """Recognize the existing blocked claim, never a caller-made proof flag."""
    metadata = attempt.get("metadata") or {}
    claim = metadata.get("gm7_replacement")
    if not isinstance(claim, Mapping) or type(claim.get("version")) is not int or claim["version"] != 1:
        return None
    if (
        attempt.get("state") not in {"operator_review", "superseded"}
        or attempt.get("operator_review_reason")
        not in {"commercial_terms_incompatible", "gm7_replacement_provider_proof_required"}
        or not isinstance(claim.get("operation_id"), str)
        or not claim["operation_id"].strip()
        or claim.get("predecessor_attempt_id") != str(attempt.get("id"))
        or claim.get("predecessor_session_id") != attempt.get("stripe_checkout_id")
        or claim.get("phase") not in (None, "provider_operation_not_admitted")
        or metadata.get("gm7_reconciliation_required")
    ):
        return None
    try:
        requested = commercial.normalize_terms(claim["requested_terms"])
    except (KeyError, TypeError, ValueError):
        return None
    if (
        requested.product_key != ORDINARY_MEMBERSHIP_PRODUCT_KEY
        or requested.runtime_channel != ORDINARY_MEMBERSHIP_RUNTIME_CHANNEL
        or requested.provider != "stripe"
        or requested.provider_mode != metadata.get("stripe_mode")
    ):
        return None
    return claim


def _gm7_expired_attempt_with_retained_expiry(attempt) -> bool:
    """An ordinary expired row whose retained financial signal is Stripe's expiry.

    Such a row has no blocked claim to recognize; its proof is the retained
    ``checkout.session.expired`` ingress row, re-read and interpreted like a
    claim's. Rows that already carry written terminal evidence are read by
    ``_gm7_safe_restart`` directly and are not re-derived; rows under a
    replacement claim or a reconciliation flag keep their own paths.
    """
    metadata = attempt.get("metadata") or {}
    if (
        attempt.get("state") != "expired"
        or attempt.get("superseded_by_attempt_id")
        or metadata.get("gm7_replacement")
        or metadata.get("gm7_reconciliation_required")
        or isinstance(metadata.get("provider_verification"), Mapping)
    ):
        return False
    financial = metadata.get("gm7_financial_events")
    items = financial.get("items") if isinstance(financial, Mapping) else None
    return isinstance(items, list) and any(
        isinstance(item, Mapping) and item.get("event_type") == "checkout.session.expired" for item in items
    )


def _gm7_terminal_proof(snapshot, attempt):
    proof = (snapshot.get("_gm7_terminal_evidence") or {}).get(str(attempt.get("id")))
    return proof if isinstance(proof, commercial.TerminalCheckoutEvidence) else None


def _gm7_retained_event_matches_attempt(event_row, attempt, order, event_ids):
    if event_row.get("event_id") in event_ids:
        return True
    event = event_row.get("payload") or {}
    data = event.get("data") if isinstance(event, Mapping) else None
    payload = data.get("object") if isinstance(data, Mapping) else None
    if not isinstance(payload, Mapping):
        return False
    carried = payload.get("metadata") or {}
    if isinstance(carried, Mapping) and (
        carried.get("order_id") == str(order["id"]) or carried.get("checkout_attempt_id") == str(attempt["id"])
    ):
        return True
    references = {
        attempt.get("stripe_checkout_id"),
        order.get("stripe_subscription_id"),
        order.get("stripe_payment_intent"),
    }
    references.discard(None)
    references.discard("")
    if isinstance(payload.get("id"), str) and payload["id"] in references:
        return True
    return any(
        value in references for value in _gm7_event_references(str(event.get("type") or ""), payload).values() if value
    )


def _gm7_terminal_observation_conflicts(value):
    """Retained financial signals cannot be erased by a later expiry receipt.

    An old open/unpaid observation is consistent with subsequent expiry. Missing
    commercial terms alone are not payment evidence, and customer credit fields
    are outside this check.
    """
    if not isinstance(value, Mapping):
        return False
    if "payment_conflict" in value and value["payment_conflict"] is not False:
        return True
    if value.get("payment_status") not in (None, "unpaid"):
        return True
    for key in ("status", "provider_status", "terminal_state"):
        state = value.get(key)
        if state is not None and (
            not isinstance(state, str)
            or state not in {"open", "expired", "canceled", "cancelled", "failed", "unknown", "unverified"}
        ):
            return True
    for key in (
        "subscription",
        "subscription_id",
        "stripe_subscription_id",
        "payment_intent",
        "payment_intent_id",
        "stripe_payment_intent",
        "invoice",
        "invoice_id",
        "charge",
        "charge_id",
        "provider_payment_reference",
    ):
        if key in value and value[key] is not None and value[key] != "":
            return True
    return any(
        _gm7_terminal_observation_conflicts(value.get(key))
        for key in (
            "observed",
            "creation_confirmation",
            "provider_observation",
            "references",
            "payload",
            "data",
            "object",
        )
    )


async def _gm7_load_terminal_evidence(snapshot, *, user_id, email, provider_mode, conn):
    """Re-read raw proof in the caller's snapshot; GET invokes no mutation path."""
    snapshot["_gm7_terminal_evidence"] = {}
    attempts = snapshot.get("attempts") or []
    candidates = [
        a for a in attempts if _gm7_terminal_claim(a) is not None or _gm7_expired_attempt_with_retained_expiry(a)
    ]
    if not candidates or provider_mode not in {"test", "live"}:
        return
    if any((a.get("metadata") or {}).get("gm7_reconciliation_required") for a in attempts):
        return
    subject = await membership_support_repo.get_checkout_subject_identity(user_id, conn=conn)
    mapping = snapshot.get("customer_mapping") or {}
    if (
        not subject
        or str(subject.get("user_id")) != user_id
        or str(subject.get("email") or "").strip().lower() != email
        or subject.get("deletion_state") != "active"
        or str(mapping.get("user_id")) != user_id
    ):
        return
    for attempt in candidates:
        order = _gm7_order(snapshot, attempt)
        if (
            not order
            or order.get("status") not in {"pending", "canceled"}
            or any(
                order.get(k) for k in ("stripe_subscription_id", "stripe_payment_intent", "provider_payment_reference")
            )
            or any(str(p.get("order_id")) == str(order["id"]) for p in snapshot.get("payments", []))
        ):
            continue
        metadata = attempt.get("metadata") or {}
        financial = metadata.get("gm7_financial_events", {"version": 1, "items": []})
        observations = metadata.get("gm7_provider_observations", {"version": 1, "items": []})
        if any(not isinstance(v, Mapping) or type(v.get("version")) is not int or v["version"] != 1
               or not isinstance(v.get("items"), list) or not all(isinstance(i, Mapping) for i in v["items"])
               for v in (financial, observations)):
            continue
        if (_gm7_terminal_observation_conflicts(metadata.get("gm7_creation_confirmation"))
                or any(_gm7_terminal_observation_conflicts(item) for item in observations["items"])):
            continue
        event_ids = []
        malformed = False
        for item in financial["items"]:
            if (type(item.get("version")) is not int or item["version"] != 1
                    or item.get("provider") != "stripe" or not isinstance(item.get("event_id"), str)):
                malformed = True
                break
            event_ids.append(item["event_id"])
        if malformed:
            continue
        receipts = [i for i in observations["items"] if i.get("provenance") == "retained_stripe_checkout_terminal_v1"]
        if len(receipts) > 1:
            continue
        event_ids.extend(i.get("event_id") for i in receipts if isinstance(i.get("event_id"), str))
        rows = await membership_support_repo.list_payment_event_evidence(
            event_ids=event_ids, checkout_ids=[str(attempt.get("stripe_checkout_id") or "")],
            order_ids=[str(order["id"])], attempt_ids=[str(attempt["id"])],
            subscription_ids=[], payment_intent_ids=[], conn=conn,
        )
        related = [row for row in rows if _gm7_retained_event_matches_attempt(row, attempt, order, event_ids)]
        if set(event_ids) - {row["event_id"] for row in related}:
            continue
        proofs = []
        for row in related:
            proof = commercial.interpret_terminal_checkout_evidence(
                attempt, order, row, subject_id=user_id, email=email,
                customer_id=mapping.get("customer_id"), provider_mode=provider_mode,
            )
            # Completion, processing, payment, malformed or contradictory
            # correlated events cannot disappear behind a later expiry signal.
            if proof is None:
                malformed = True
                break
            items = [i for i in financial["items"] if i.get("event_id") == proof.event_id]
            for item in items:
                if (item.get("event_type") != "checkout.session.expired"
                        or item.get("evidence_fingerprint") != proof.evidence_fingerprint
                        or item.get("subject_id") != user_id
                        or item.get("attempt_id") != str(attempt["id"])
                        or item.get("order_id") != str(order["id"])
                        or item.get("correlation_proven") is False):
                    malformed = True
            proofs.append(proof)
        if malformed or not proofs:
            continue
        if receipts:
            proof = next((p for p in proofs if p.receipt() == receipts[0]), None)
            if proof is None:
                continue
        else:
            proof = min(proofs, key=lambda p: (p.event_created_at, p.event_id))
        expected_receipt = proof.receipt()
        if any(item.get("observation_id") == expected_receipt["observation_id"] and item != expected_receipt
               for item in observations["items"]):
            continue
        snapshot["_gm7_terminal_evidence"][str(attempt["id"])] = proof


def _gm7_terminal_handoff_receipt(attempt, proof, successor_id):
    return {
        "version": 1, "observation_id": f"checkout-terminal-handoff:{attempt['id']}:{successor_id}",
        "provenance": "backend_terminal_checkout_handoff_v1", "phase": "successor_reserved",
        "operation_id": attempt["metadata"]["gm7_replacement"]["operation_id"],
        "predecessor_attempt_id": str(attempt["id"]), "successor_attempt_id": str(successor_id),
        "proof_observation_id": proof.receipt()["observation_id"],
        "event_id": proof.event_id, "payload_digest": proof.payload_digest,
    }


def _gm7_terminal_handoff_valid(snapshot, attempt):
    proof = _gm7_terminal_proof(snapshot, attempt)
    successor_id = attempt.get("superseded_by_attempt_id")
    successor = next((a for a in snapshot.get("attempts", []) if str(a["id"]) == str(successor_id)), None)
    if (proof is None or successor is None or attempt.get("state") != "superseded"
            or str(successor_id) == str(attempt["id"])
            or str(successor.get("user_id")) != proof.subject_id
            or successor.get("product_key") != ORDINARY_MEMBERSHIP_PRODUCT_KEY
            or successor.get("runtime_channel") != ORDINARY_MEMBERSHIP_RUNTIME_CHANNEL
            or (successor.get("metadata") or {}).get("gm7_request_id") != str(successor_id)
            or successor.get("provider_idempotency_key_hash") == attempt.get("provider_idempotency_key_hash")):
        return False
    expected = _gm7_terminal_handoff_receipt(attempt, proof, successor_id)
    for row in (attempt, successor):
        envelope = (row.get("metadata") or {}).get("gm7_provider_observations") or {}
        items = envelope.get("items") if isinstance(envelope, Mapping) else None
        if not isinstance(items, list) or expected not in items:
            return False
        if any(isinstance(item, Mapping) and item.get("observation_id") == expected["observation_id"]
               and item != expected for item in items):
            return False
    return proof.receipt() in attempt["metadata"]["gm7_provider_observations"]["items"]


async def _gm7_reserve_terminal_successor(*, snapshot, conn, **successor_params):
    """Cancel, release the active key, reserve and link in one caller savepoint.

    Old claims and their requested terms stay unchanged. The new reservation
    owns a fresh identity/key; it receives a receipt, never the old blocked claim.
    """
    predecessors = [a for a in snapshot.get("attempts", [])
                    if a.get("state") == "operator_review" and _gm7_terminal_proof(snapshot, a) is not None]
    if not predecessors:
        return await checkout_attempts_repo.create_attempt(**successor_params, conn=conn)
    if len(predecessors) != 1:
        raise checkout_attempts_repo.CheckoutAttemptConflict()
    predecessor = predecessors[0]
    proof = _gm7_terminal_proof(snapshot, predecessor)
    receipt = proof.receipt()
    handoff = _gm7_terminal_handoff_receipt(predecessor, proof, successor_params["attempt_id"])
    result = await _cancel_expired_membership_checkout_order(
        order=_gm7_order(snapshot, predecessor),
        payload={"id": proof.session_id, "subscription": None, "customer": proof.customer_id}, conn=conn,
    )
    if result not in {"expired", "canceled"}:
        raise checkout_attempts_repo.CheckoutAttemptConflict()
    previous_reason = predecessor.get("operator_review_reason")
    operation_id = predecessor["metadata"]["gm7_replacement"]["operation_id"]
    expired = await checkout_attempts_repo.transition_ordinary_attempt(
        attempt_id=proof.attempt_id, expected_states=("operator_review",), state="expired",
        recovery_action="restart_checkout", expected_operation_id=operation_id,
        operator_review_reason=previous_reason,
        metadata_patch={"gm7_provider_observations": {"version": 1, "items": [receipt]}}, conn=conn,
    )
    if expired is None:
        raise checkout_attempts_repo.CheckoutAttemptConflict()
    successor_params["metadata"] = {
        **successor_params["metadata"],
        "gm7_provider_observations": {"version": 1, "items": [handoff]},
    }
    successor = await checkout_attempts_repo.create_attempt(**successor_params, conn=conn)
    superseded = await checkout_attempts_repo.transition_ordinary_attempt(
        attempt_id=proof.attempt_id, expected_states=("expired",), state="superseded",
        recovery_action="none", expected_operation_id=operation_id,
        operator_review_reason=previous_reason, superseded_by_attempt_id=successor["id"],
        metadata_patch={"gm7_provider_observations": {"version": 1, "items": [handoff]}}, conn=conn,
    )
    if superseded is None:
        raise checkout_attempts_repo.CheckoutAttemptConflict()
    return successor
