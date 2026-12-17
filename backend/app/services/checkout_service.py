from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .. import stripe_client_facade as stripe
from fastapi import HTTPException, status
from starlette.concurrency import run_in_threadpool

from .. import repositories, schemas
from .. import stripe_account_guard, stripe_mode
from ..config import settings
from ..repositories.course_checkout_rights import CoursePurchaseConflict, require_no_course_access
from ..repositories import courses as courses_repo
from ..repositories import orders as orders_repo
from ..repositories import payments as payments_repo
from . import stripe_customers as stripe_customers_service
from .course_checkout_recovery import proven_expired
from .purchase_receipt import return_url as purchase_return_url
from .checkout_order_idempotency import (
    checkout_order_idempotency_key_hash,
    derive_checkout_order_idempotency_key,
)

RETURN_PATH = "checkout/return?session_id={CHECKOUT_SESSION_ID}"
CANCEL_PATH = "checkout/cancel"
RETURN_DEEP_LINK = f"aveliapp://{RETURN_PATH}"
CANCEL_DEEP_LINK = "aveliapp://checkout/cancel"
_COURSE_ENROLLMENT_SOURCE_PURCHASE = "purchase"
_COURSE_ENROLLMENT_SOURCE_INTRO = "intro"


@dataclass(frozen=True)
class CourseCheckoutState:
    amount_cents: int
    currency: str
    product_id: str
    price_id: str


def _default_checkout_urls() -> tuple[str, str]:
    base = (settings.frontend_base_url or "").rstrip("/")
    success_http = f"{base}/{RETURN_PATH}" if base else None
    cancel_http = f"{base}/{CANCEL_PATH}" if base else None
    success_url = settings.checkout_success_url or success_http or RETURN_DEEP_LINK
    cancel_url = settings.checkout_cancel_url or cancel_http or CANCEL_DEEP_LINK
    return success_url, cancel_url


def _require_stripe() -> stripe_mode.StripeContext:
    try:
        context = stripe_mode.resolve_stripe_context()
    except stripe_mode.StripeConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return context


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _order_metadata(order: Mapping[str, Any]) -> Mapping[str, Any]:
    metadata = order.get("metadata")
    return metadata if isinstance(metadata, Mapping) else {}


PAYMENT_PROCESSING_DETAIL = (
    "Betalningen för ditt tidigare köp av den här kursen behandlas fortfarande. "
    "Du behöver inte betala igen. Syns kursen inte under Mina kurser inom en "
    "stund, kontakta support."
)
SESSION_UNVERIFIED_DETAIL = (
    "Din tidigare betalningssession kunde inte kontrolleras hos Stripe just nu, "
    "så inget nytt köp har startats. Försök igen om en stund."
)
COURSE_CHECKOUT_PAYMENT_PROCESSING = "course_checkout_payment_processing"
COURSE_CHECKOUT_SESSION_UNVERIFIED = "course_checkout_session_unverified"


class CourseCheckoutRefusal(HTTPException):
    """A refusal the buyer is meant to read. The route answers it in the
    canonical error envelope (`status`, `error_code`, `message`), which the
    app shows as it is; a bare `detail` text the app does not know is shown
    as the generic "try again", the opposite of what these two say."""

    def __init__(self, *, status_code: int, error_code: str, message: str, order_id: str | None = None) -> None:
        super().__init__(status_code=status_code, detail=message)
        self.error_code = error_code
        self.message = message
        self.order_id = order_id

    def envelope(self) -> dict[str, str]:
        result = {"status": "error", "error_code": self.error_code, "message": self.message}
        if self.order_id is not None:
            result["order_id"] = self.order_id
        return result


def _course_conflict(reason: str, *, order_id: str | None = None) -> CourseCheckoutRefusal:
    messages = {
        "already_owned": "Du har redan tillgång till kursen. Öppna den under Mina kurser.",
        "access_review": "Din tidigare kursåtkomst behöver kontrolleras. Kontakta support innan du köper.",
        "payment_processing": PAYMENT_PROCESSING_DETAIL,
    }
    return CourseCheckoutRefusal(status_code=409, error_code=f"course_checkout_{reason}", message=messages[reason], order_id=order_id)


async def _resume_saved_checkout_session(
    order: Mapping[str, Any],
) -> tuple[schemas.CheckoutCreateResponse | None, str | None]:
    metadata = _order_metadata(order)
    session_id = _optional_text(order.get("stripe_checkout_id")) or _optional_text(
        metadata.get("stripe_checkout_id")
    )
    if not session_id:
        return None, None
    context = _require_stripe()
    try:
        session = await run_in_threadpool(
            lambda: stripe_account_guard.call(
                context, stripe.checkout.Session.retrieve, session_id,
                **({"expand": ["payment_intent"]} if order.get("previous_course_terms") else {}),
            )
        )
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise CourseCheckoutRefusal(
            status_code=status.HTTP_502_BAD_GATEWAY,
            error_code=COURSE_CHECKOUT_SESSION_UNVERIFIED,
            message=SESSION_UNVERIFIED_DETAIL,
        ) from exc
    session_status = _optional_text(session.get("status"))
    if order.get("previous_course_terms"):
        if (session.get("id") != session_id or session.get("client_reference_id") != str(order["id"])
                or session.get("currency") != order["currency"] or session.get("amount_total") != order["amount_cents"]):
            raise _course_conflict("access_review")
        if session_status == "expired" and not proven_expired(
            {**order, "session_id": session_id}, session, live=context.mode.value == "live"
        ):
            raise _course_conflict("access_review")
        if session_status == "open":
            raise CourseCheckoutRefusal(
                status_code=409, error_code=COURSE_CHECKOUT_PAYMENT_PROCESSING,
                message="Du har redan en öppen kassa med ett annat pris. Det nya priset kan användas när den tidigare kassan har löpt ut.",
            )
    if session_status == "open":
        url = _optional_text(session.get("url")) or _optional_text(
            metadata.get("stripe_checkout_url")
        )
        # A session naming another order (a mis-written reference) is never
        # handed out: it carries that order's amount and buyer.
        if not url or _optional_text(session.get("client_reference_id")) not in (
            None,
            str(order["id"]),
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Stripe-sessionen kan inte återupptas",
            )
        if (
            _optional_text(metadata.get("stripe_checkout_url")) != url
            or _optional_text(order.get("stripe_checkout_id")) != session_id
        ):
            await repositories.set_order_checkout_reference(
                order_id=order["id"],
                checkout_id=session_id,
                payment_intent=_optional_text(session.get("payment_intent")),
                metadata_patch={
                    "stripe_checkout_id": session_id,
                    "stripe_checkout_url": url,
                },
            )
        return (
            schemas.CheckoutCreateResponse(
                url=url,
                session_id=session_id,
                order_id=str(order["id"]),
            ),
            None,
        )
    if session_status == "expired":
        if session.get("payment_status") == "paid" or (
            order.get("previous_course_terms") and session.get("payment_status") != "unpaid"
        ):
            raise _course_conflict("access_review")
        return None, session_id
    if session_status == "complete":
        if _optional_text(
            session.get("payment_status")
        ) == "unpaid" and orders_repo.course_checkout_session_failed(order, session_id):
            # Stripe's own `checkout.session.async_payment_failed` for this
            # session is on the order: it can never be paid, so it is replaced.
            return None, session_id
        raise CourseCheckoutRefusal(
            status_code=status.HTTP_409_CONFLICT,
            error_code=COURSE_CHECKOUT_PAYMENT_PROCESSING,
            message=PAYMENT_PROCESSING_DETAIL,
        )
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Stripe-sessionen kan inte återupptas",
    )


def _normalized_price_currency(value: Any) -> str | None:
    currency = str(value or "").strip().lower()
    if len(currency) != 3:
        return None
    if not all("a" <= char <= "z" for char in currency):
        return None
    return currency


def _course_required_enrollment_source(course: Mapping[str, Any]) -> str | None:
    required_source = str(course.get("required_enrollment_source") or "").strip().lower()
    if required_source in {
        _COURSE_ENROLLMENT_SOURCE_PURCHASE,
        _COURSE_ENROLLMENT_SOURCE_INTRO,
    }:
        return required_source
    return None


def _course_price_amount_cents(course: Mapping[str, Any]) -> int | None:
    try:
        return int(course.get("price_amount_cents") or 0)
    except (TypeError, ValueError):
        return None


def _required_course_mapping_id(course: Mapping[str, Any], field: str) -> str | None:
    value = course.get(field)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _resolve_course_checkout_state(course: Mapping[str, Any]) -> CourseCheckoutState:
    required_source = _course_required_enrollment_source(course)
    if required_source == _COURSE_ENROLLMENT_SOURCE_INTRO:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Introduction courses cannot be purchased",
        )
    if required_source != _COURSE_ENROLLMENT_SOURCE_PURCHASE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Course is not purchasable",
        )
    if not bool(course.get("sellable")):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Kursen hittades inte",
        )

    amount_cents = _course_price_amount_cents(course)
    if amount_cents is None or amount_cents <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kursen saknar Stripe-pris",
        )

    currency = _normalized_price_currency(course.get("price_currency"))
    if currency is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kursen saknar giltig valuta",
        )

    product_id = _required_course_mapping_id(course, "stripe_product_id")
    if product_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kursen saknar Stripe-produkt",
        )

    price_id = _required_course_mapping_id(course, "active_stripe_price_id")
    if price_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kursen saknar Stripe-pris",
        )

    return CourseCheckoutState(
        amount_cents=amount_cents,
        currency=currency,
        product_id=product_id,
        price_id=price_id,
    )


async def can_purchase_course(
    user: Mapping[str, Any],
    course: Mapping[str, Any],
) -> tuple[bool, str | None]:
    user_id = str(user.get("id") or "").strip()
    if not user_id:
        return False, "Användar-id saknas"

    try:
        _resolve_course_checkout_state(course)
        course_id = course.get("id")
        if not course_id:
            return False, "Kursen saknar id"
        await require_no_course_access(user_id, course_id)
    except CoursePurchaseConflict as exc:
        return False, _course_conflict(exc.code).message
    except HTTPException as exc:
        return False, str(exc.detail)
    return True, None


async def create_course_checkout(
    user: Mapping[str, Any],
    slug: str,
) -> schemas.CheckoutCreateResponse:
    course = await courses_repo.get_course_by_slug(slug)
    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Kursen hittades inte",
        )
    user_id_value = user.get("id")
    if not user_id_value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Användar-id saknas",
        )
    user_id = str(user_id_value)
    checkout_state = _resolve_course_checkout_state(course)

    course_id_value = course.get("id")
    if not course_id_value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kursen saknar id",
        )
    # Report a delivered course even if Stripe is unavailable. Reservation
    # repeats the check under lock, after the customer has been prepared.
    try:
        await require_no_course_access(user_id, course_id_value)
    except CoursePurchaseConflict as exc:
        raise _course_conflict(exc.code, order_id=exc.order_id) from exc

    stripe_context = _require_stripe()
    await run_in_threadpool(stripe_account_guard.ensure_expected_account, stripe_context)
    try:
        customer_id = await stripe_customers_service.ensure_customer_id(user)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    course_slug = str(course.get("slug") or slug)
    metadata: dict[str, Any] = {
        "user_id": user_id,
        "course_id": str(course_id_value),
        "course_slug": course_slug,
        "price_id": checkout_state.price_id,
        "checkout_type": "course",
        "stripe_mode": stripe_context.mode.value,
        "idempotency_key_authority": "checkout_order",
    }

    async def reserve_order():
        try:
            return await repositories.get_or_create_pending_course_checkout_order(
                user_id=user_id, course_id=str(course_id_value),
                amount_cents=checkout_state.amount_cents, currency=checkout_state.currency,
                price_id=checkout_state.price_id, metadata=metadata, stripe_customer_id=customer_id,
            )
        except CoursePurchaseConflict as exc:
            raise _course_conflict(exc.code, order_id=exc.order_id) from exc

    order = await reserve_order()
    resumed_response, replaced_session_id = await _resume_saved_checkout_session(order)
    if order.get("previous_course_terms"):
        if not replaced_session_id:
            raise _course_conflict("access_review")
        await orders_repo.close_expired_course_order(
            user_id=user_id, course_id=course_id_value, order_id=order["id"], session_id=replaced_session_id,
        )
        order = await reserve_order()
        if order.get("previous_course_terms"):
            raise _course_conflict("access_review")
        resumed_response, replaced_session_id = await _resume_saved_checkout_session(order)
    if resumed_response is not None:
        return resumed_response

    customer_id = _optional_text(order.get("stripe_customer_id")) or customer_id
    metadata["order_id"] = str(order["id"])
    # Stripe keeps an idempotency key as long as it keeps a session: a session
    # replacing a dead one needs a key the dead one never had.
    replacement_parts = (
        [f"replaces:{replaced_session_id}"] if replaced_session_id else []
    )
    provider_idempotency_key = derive_checkout_order_idempotency_key(
        stripe_mode=stripe_context.mode.value,
        checkout_type="course",
        order_id=order["id"],
        logical_parts=[
            user_id,
            str(course_id_value),
            checkout_state.price_id,
            checkout_state.amount_cents,
            checkout_state.currency,
            *replacement_parts,
        ],
    )
    provider_idempotency_key_hash = checkout_order_idempotency_key_hash(
        provider_idempotency_key
    )
    metadata["idempotency_key_hash"] = provider_idempotency_key_hash

    success_url, cancel_url = (purchase_return_url(url, str(order["id"])) for url in _default_checkout_urls())
    line_items = [{"price": checkout_state.price_id, "quantity": 1}]

    checkout_kwargs: dict[str, Any] = {
        "mode": "payment",
        "customer": customer_id,
        "line_items": line_items,
        "success_url": success_url,
        "cancel_url": cancel_url,
        "metadata": metadata,
        "client_reference_id": str(order["id"]),
        "locale": "sv",
        "idempotency_key": provider_idempotency_key,
    }

    try:
        session = await run_in_threadpool(lambda: stripe_account_guard.call(stripe_context, stripe.checkout.Session.create, **checkout_kwargs))
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Kunde inte skapa Stripe-betalningssession",
        ) from exc

    url = session.get("url")
    if not isinstance(url, str) or not url:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Stripe-session saknar betalningsadress",
        )

    metadata_patch: dict[str, Any] = {
        "order_id": str(order["id"]),
        "stripe_checkout_id": session.get("id"),
        "stripe_checkout_url": url,
        "idempotency_key_hash": provider_idempotency_key_hash,
    }
    if replaced_session_id:
        metadata_patch["replaced_stripe_checkout_id"] = replaced_session_id
    await repositories.set_order_checkout_reference(
        order_id=order["id"],
        checkout_id=session.get("id"),
        payment_intent=session.get("payment_intent"),
        customer_id=customer_id,
        metadata_patch=metadata_patch,
    )

    return schemas.CheckoutCreateResponse(
        url=url,
        session_id=session.get("id"),
        order_id=str(order["id"]),
    )


async def apply_valid_one_off_withdrawal(
    user: Mapping[str, Any],
    *,
    order_id: str,
) -> dict[str, Any]:
    return await _apply_one_off_refund_resolution(
        user,
        order_id=order_id,
        resolution_kind="withdrawal",
    )


async def apply_one_off_remedy(
    user: Mapping[str, Any],
    *,
    order_id: str,
) -> dict[str, Any]:
    return await _apply_one_off_refund_resolution(
        user,
        order_id=order_id,
        resolution_kind="remedy",
    )


async def handle_payment_intent_succeeded(
    payload: dict[str, Any],
) -> dict[str, Any] | None:
    payment_intent_id = str(payload.get("id") or "").strip()
    order = None
    if payment_intent_id:
        order = await repositories.get_order_by_payment_intent(payment_intent_id)
    if order and order.get("order_type") in {"gift_card", "own_session"}:
        return dict(order)
    if order and str(order.get("stripe_checkout_id") or "").strip():
        # Checkout-session purchases must settle only from the checkout-session
        # webhook path, never from payment_intent.succeeded.
        return dict(order)
    if order and order.get("course_id"):
        return dict(order)

    metadata = payload.get("metadata") or {}
    if not isinstance(metadata, dict):
        metadata = {}
    order_id = metadata.get("order_id")
    if not order_id:
        return None

    order = await repositories.get_order(order_id)
    if not order:
        return None
    if order.get("order_type") in {"gift_card", "own_session"}:
        # Gifts are settled only by their exact Checkout Session proof, even
        # when a lost create response left stripe_checkout_id unset locally.
        return order
    if order.get("course_id"):
        return order
    if order.get("status") == "paid":
        return order

    updated_order = await payments_repo.mark_order_paid(
        order_id,
        payment_intent=payment_intent_id,
        checkout_id=None,
    )
    return updated_order


async def _apply_one_off_refund_resolution(
    user: Mapping[str, Any],
    *,
    order_id: str,
    resolution_kind: str,
) -> dict[str, Any]:
    context = _require_stripe()

    user_id = str(user.get("id") or "").strip()
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Användar-id saknas",
        )

    order = await repositories.get_user_order(order_id, user_id)
    if not order:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Beställningen hittades inte",
        )

    order_type = str(order.get("order_type") or "").strip().lower()
    if order_type not in {"one_off", "bundle"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Beställningen är inte en enstaka digital produkt",
        )

    order_status = str(order.get("status") or "").strip().lower()
    if order_status != "paid":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Beställningen är inte betalad och kan inte åtgärdsåterbetalas",
        )

    payment_intent_id = await _resolve_one_off_refund_payment_intent(order)

    def _create_refund(key) -> dict[str, Any]:
        from .education_stripe_client import API_VERSION

        return stripe_account_guard.call(
            context,
            stripe.Refund.create,
            payment_intent=payment_intent_id,
            idempotency_key=key,
            stripe_version=API_VERSION,
            metadata={
                "resolution_kind": resolution_kind,
                "order_id": str(order["id"]),
                "checkout_type": "one_off",
                "user_id": user_id,
            },
        )

    try:
        from .one_off_refund_service import reconcile, record_review
        from .education_stripe_client import EducationStripeClient, reference

        client = await run_in_threadpool(EducationStripeClient, context)
        # Verify the original charge and local ownership before moving money.
        # This also recovers a refund whose first HTTP response was lost.
        intent = (
            await run_in_threadpool(client.payment_intent, payment_intent_id)
        ).data
        charge_id = reference(intent.get("latest_charge"))
        if intent.get("id") != payment_intent_id or not charge_id:
            await record_review(order, "Missing original Stripe charge")
            raise HTTPException(
                status_code=409, detail="Återbetalningen behöver stämmas av"
            )
        original = dict(order, stripe_payment_intent=payment_intent_id)
        facts = {
            "id": charge_id,
            "payment_intent": payment_intent_id,
            "livemode": context.mode.value == "live",
        }
        snapshot = await run_in_threadpool(client.refund_snapshot, charge_id)
        receipt = await reconcile(original, facts, snapshot)
        if receipt.get("status") == "manual_review":
            raise HTTPException(
                status_code=409, detail="Återbetalningen behöver stämmas av"
            )
        awaiting = any(
            r.get("status") in ("pending", "requires_action")
            for r in snapshot["refunds"]
        )
        if receipt["refunded_amount_cents"] < order["amount_cents"] and not awaiting:
            key = f"aveli:one-off-refund:{order['id']}:{resolution_kind}"
            terminal_ids = sorted(
                r["id"]
                for r in snapshot["refunds"]
                if r["status"] in ("failed", "canceled")
            )
            if terminal_ids:
                import hashlib

                key += ":" + hashlib.sha256(",".join(terminal_ids).encode()).hexdigest()
            refund = await run_in_threadpool(_create_refund, key)
            if (
                reference(refund.get("charge")) != charge_id
                or reference(refund.get("payment_intent")) != payment_intent_id
            ):
                await record_review(order, "Stripe refund response identity mismatch")
                raise HTTPException(
                    status_code=502,
                    detail="Återbetalningens identitet kunde inte bekräftas",
                )
            snapshot = await run_in_threadpool(client.refund_snapshot, charge_id)
            if not any(r.get("id") == refund.get("id") for r in snapshot["refunds"]):
                raise HTTPException(
                    status_code=503, detail="Återbetalningen väntar på verifiering"
                )
            receipt = await reconcile(original, facts, snapshot)
            if receipt.get("status") == "manual_review":
                raise HTTPException(
                    status_code=409, detail="Återbetalningen behöver stämmas av"
                )
    except ValueError as exc:
        raise HTTPException(
            status_code=409, detail="Återbetalningen behöver stämmas av"
        ) from exc
    except stripe.error.InvalidRequestError as exc:  # type: ignore[attr-defined]
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Stripe kunde inte skapa återbetalningen",
        ) from exc
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Stripe-fel vid återbetalning av digital produkt",
        ) from exc

    return {
        "ok": True,
        "order_id": str(order["id"]),
        "resolution_kind": resolution_kind,
        "payment_intent_id": payment_intent_id,
        "refund_confirmed": receipt["refunded_amount_cents"] == order["amount_cents"],
        "revoked_course_ids": receipt["revoked_course_ids"],
        "retained_course_ids": receipt["retained_course_ids"],
    }


async def _resolve_one_off_refund_payment_intent(order: Mapping[str, Any]) -> str:
    payment_intent_id = str(order.get("stripe_payment_intent") or "").strip()
    if payment_intent_id.startswith("pi_"):
        return payment_intent_id

    latest_payment = await payments_repo.get_latest_payment_for_order(
        str(order["id"]),
        status="paid",
    )
    provider_reference = str(
        (latest_payment or {}).get("provider_reference") or ""
    ).strip()
    if provider_reference.startswith("pi_"):
        return provider_reference
    original_payload = (latest_payment or {}).get("raw_payload") or {}
    recorded_intent = (
        original_payload.get("payment_intent")
        if isinstance(original_payload, Mapping)
        else None
    )
    if isinstance(recorded_intent, str) and recorded_intent.startswith("pi_"):
        return recorded_intent
    from .one_off_refund_service import record_review

    await record_review(order, "Missing payment intent in original paid journal")
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Beställningen saknar betalningsreferens för återbetalning",
    )
