from __future__ import annotations

import hashlib
import json
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator, Mapping, Sequence
from uuid import UUID

from .course_checkout_recovery import recover_before_package_sale
from .. import stripe_client_facade as stripe
from psycopg import Error as PsycopgError
from starlette.concurrency import run_in_threadpool

from .. import stripe_account_guard
from .. import repositories, stripe_mode
from ..repositories import special_offers as special_offers_repo
from ..repositories import teacher_offer_campaigns as teacher_offer_campaigns_repo
from ..schemas.checkout import CheckoutCreateResponse
from . import special_offer_checkout_availability
from . import special_offer_closed_state
from . import special_offers_service
from . import stripe_customers as stripe_customers_service
from .checkout_order_idempotency import (
    checkout_order_idempotency_key_hash,
    derive_checkout_order_idempotency_key,
)
from .checkout_service import _default_checkout_urls

logger = logging.getLogger(__name__)

OFFER_NOT_FOUND = "offer_not_found"
OFFER_NOT_ACTIVE = "offer_not_active"
OFFER_NOT_SELLABLE = "offer_not_sellable"
OFFER_NOT_PREPARED = "offer_not_prepared"
OFFER_STATE_STALE = "offer_state_stale"
OFFER_MAPPING_MISSING = "offer_mapping_missing"
OFFER_CHECKOUT_NOT_READY = "offer_checkout_not_ready"
PACKAGE_DESCRIPTION_NOT_CURRENT = "package_description_not_current"
IMAGE_NOT_CURRENT = "image_not_current"
INCLUDED_COURSES_NOT_READY = "included_courses_not_ready"
CHECKOUT_CUSTOMER_FAILED = "checkout_customer_failed"
CHECKOUT_ORDER_FAILED = "checkout_order_failed"
CHECKOUT_PROVIDER_UNAVAILABLE = "checkout_provider_unavailable"
CHECKOUT_SESSION_CREATE_FAILED = "checkout_session_create_failed"
CHECKOUT_SESSION_INVALID = "checkout_session_invalid"
# Stripe could not be asked whether the saved session can still be paid: the
# saved link is not handed out, and no new purchase is started.
CHECKOUT_SESSION_UNVERIFIED = "checkout_session_unverified"
# The saved session is complete: a payment is being or has been made on it.
CHECKOUT_PAYMENT_PROCESSING = "special_offer_checkout_payment_processing"
COMMERCE_NOT_ENABLED = "commerce_not_enabled"
INVALID_REQUEST_SHAPE = "invalid_request_shape"
DIRECT_CHECKOUT_RETIRED = "special_offer_direct_checkout_retired"


@dataclass(frozen=True)
class _CheckoutSubject:
    special_offer_id: str
    teacher_id: str
    amount_cents: int
    currency: str
    stripe_product_id: str
    stripe_price_id: str
    state_hash: str
    prepared_state_hash: str
    snapshot_courses: list[dict[str, Any]]
    snapshot_signature: str


class SpecialOfferCheckoutError(Exception):
    def __init__(self, error_code: str, *, status_code: int) -> None:
        super().__init__(error_code)
        self.error_code = error_code
        self.status_code = status_code


class SpecialOfferClosedError(SpecialOfferCheckoutError):
    """Block purchase for archived offers and elapsed campaign windows."""

    def __init__(self, error_code: str) -> None:
        super().__init__(error_code, status_code=409)
        self.message = special_offer_closed_state.CLOSED_MESSAGE_SV


@recover_before_package_sale(lambda: SpecialOfferCheckoutError("course_checkout_payment_processing", status_code=409))
async def create_checkout_session(
    db: Any,
    *,
    special_offer_id: UUID | str,
    user: Mapping[str, Any],
) -> CheckoutCreateResponse:
    """Create a hosted Checkout Session without enabling runtime availability."""
    user_id = _required_text(
        user.get("id") if isinstance(user, Mapping) else None,
        CHECKOUT_CUSTOMER_FAILED,
        status_code=400,
    )

    offer, readiness, course_rows = await _load_checkout_authority(
        db,
        special_offer_id=special_offer_id,
    )
    subject = _validate_checkout_subject(
        offer=offer,
        readiness=readiness,
        course_rows=course_rows,
    )

    stripe_context = _require_stripe_context()
    await run_in_threadpool(stripe_account_guard.ensure_expected_account, stripe_context)
    try:
        customer_id = await stripe_customers_service.ensure_customer_id(user)
    except RuntimeError as exc:
        raise SpecialOfferCheckoutError(
            CHECKOUT_CUSTOMER_FAILED,
            status_code=502,
        ) from exc

    order_metadata = _checkout_metadata(
        subject,
        user_id=user_id,
        stripe_mode=stripe_context.mode.value,
    )

    try:
        order = await repositories.get_or_create_pending_special_offer_checkout_order(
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
        )
    except (PsycopgError, ValueError, RuntimeError) as exc:
        raise SpecialOfferCheckoutError(
            CHECKOUT_ORDER_FAILED,
            status_code=500,
        ) from exc

    resumed_response, replaced_session_id = await _resume_saved_checkout_session(
        order
    )
    if resumed_response is not None:
        return resumed_response

    customer_id = _optional_text(order.get("stripe_customer_id")) or customer_id
    provider_idempotency_key = derive_checkout_order_idempotency_key(
        stripe_mode=stripe_context.mode.value,
        checkout_type="special_offer",
        order_id=order["id"],
        logical_parts=[
            user_id,
            subject.special_offer_id,
            subject.stripe_price_id,
            subject.amount_cents,
            subject.currency,
            subject.state_hash,
            subject.snapshot_signature,
            *_replacement_idempotency_parts(replaced_session_id),
        ],
    )
    provider_idempotency_key_hash = checkout_order_idempotency_key_hash(
        provider_idempotency_key
    )

    session_metadata = dict(order_metadata)
    session_metadata["order_id"] = str(order["id"])
    session_metadata["idempotency_key_hash"] = provider_idempotency_key_hash
    success_url, cancel_url = _default_checkout_urls()

    try:
        session = await run_in_threadpool(
            lambda: stripe_account_guard.call(
                stripe_context,
                stripe.checkout.Session.create,
                mode="payment",
                customer=customer_id,
                line_items=[{"price": subject.stripe_price_id, "quantity": 1}],
                success_url=success_url,
                cancel_url=cancel_url,
                metadata=session_metadata,
                client_reference_id=str(order["id"]),
                locale="sv",
                idempotency_key=provider_idempotency_key,
            )
        )
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        raise SpecialOfferCheckoutError(
            CHECKOUT_SESSION_CREATE_FAILED,
            status_code=502,
        ) from exc

    url = _optional_text(session.get("url"))
    session_id = _optional_text(session.get("id"))
    if url is None or session_id is None:
        raise SpecialOfferCheckoutError(
            CHECKOUT_SESSION_INVALID,
            status_code=502,
        )

    await repositories.set_order_checkout_reference(
        order_id=order["id"],
        checkout_id=session_id,
        payment_intent=_optional_text(session.get("payment_intent")),
        customer_id=customer_id,
        metadata_patch={
            "order_id": str(order["id"]),
            "stripe_checkout_id": session_id,
            "stripe_checkout_url": url,
            "idempotency_key_hash": provider_idempotency_key_hash,
            **_replacement_metadata(replaced_session_id),
        },
    )

    return CheckoutCreateResponse(
        url=url,
        session_id=session_id,
        order_id=str(order["id"]),
    )


async def _load_checkout_authority(
    db: Any,
    *,
    special_offer_id: UUID | str,
) -> tuple[Any, Mapping[str, Any], list[Mapping[str, Any]]]:
    try:
        offer = await special_offers_service.get_offer(db, special_offer_id)
    except special_offers_service.SpecialOfferDomainError as exc:
        if exc.code == "special_offer_not_found":
            raise SpecialOfferCheckoutError(
                OFFER_NOT_FOUND,
                status_code=404,
            ) from exc
        raise SpecialOfferCheckoutError(
            exc.code,
            status_code=exc.status_code,
        ) from exc

    async with _connection_scope(db) as conn:
        readiness = await special_offers_repo.get_special_offer_readiness(
            conn,
            special_offer_id=offer.id,
        )
        course_rows = (
            await special_offers_repo.list_special_offer_discovery_course_previews(
                conn,
                [offer.id],
            )
        )
        if readiness and readiness.get("terms_version") == "education_package_v3":
            from .education_package_copy_service import restrict_readiness
            from .special_offer_usable_package_description_service import resolve_usable_special_offer_package_description
            description = await resolve_usable_special_offer_package_description(conn, special_offer_id=offer.id)
            readiness = restrict_readiness(readiness, valid=description.usable)
        # Check campaign expiry on the same connection using the database clock.
        campaign_window = (
            await teacher_offer_campaigns_repo.read_live_campaign_window(
                conn,
                special_offer_id=str(offer.id),
            )
            if readiness
            else None
        )
    authority = dict(readiness or {})
    if campaign_window is not None:
        authority[special_offer_closed_state.CAMPAIGN_ENDS_AT_KEY] = campaign_window[
            "campaign_ends_at"
        ]
        authority[special_offer_closed_state.CAMPAIGN_WINDOW_ELAPSED_KEY] = (
            campaign_window["campaign_window_elapsed"]
        )
    return offer, authority, [dict(row) for row in course_rows]


@asynccontextmanager
async def _connection_scope(db: Any) -> AsyncIterator[Any]:
    if hasattr(db, "cursor") and hasattr(db, "commit") and hasattr(db, "rollback"):
        yield db
        return
    if hasattr(db, "connection"):
        async with db.connection() as conn:  # type: ignore[attr-defined]
            yield conn
        return
    raise SpecialOfferCheckoutError(
        "special_offer_invalid_db_handle",
        status_code=500,
    )


def _validate_checkout_subject(
    *,
    offer: Any,
    readiness: Mapping[str, Any],
    course_rows: Sequence[Mapping[str, Any]],
) -> _CheckoutSubject:
    if not readiness:
        raise SpecialOfferCheckoutError(OFFER_NOT_FOUND, status_code=404)
    from .education_package_catalog_policy import package_sale_blocker
    if reason := package_sale_blocker(readiness):
        from .education_package_purchase_service import EducationPurchaseError
        raise EducationPurchaseError(reason)

    lifecycle_status = (
        str(readiness.get("lifecycle_status") or getattr(offer, "lifecycle_status", ""))
        .strip()
        .lower()
    )
    if lifecycle_status == "archived":
        # Keep the existing code and add a message for learners arriving after archival.
        raise SpecialOfferClosedError(OFFER_NOT_ACTIVE)
    if lifecycle_status != "active":
        raise SpecialOfferCheckoutError(OFFER_NOT_ACTIVE, status_code=409)
    if readiness.get(special_offer_closed_state.CAMPAIGN_WINDOW_ELAPSED_KEY) is True:
        raise SpecialOfferClosedError(
            special_offer_closed_state.SPECIAL_OFFER_CAMPAIGN_ENDED
        )

    state_hash = _required_text(readiness.get("state_hash"), OFFER_STATE_STALE)
    prepared_state_hash = _required_text(
        readiness.get("prepared_state_hash"),
        OFFER_NOT_PREPARED,
    )
    if readiness.get("commerce_prepared_at", readiness.get("prepared_at")) is None:
        raise SpecialOfferCheckoutError(OFFER_NOT_PREPARED, status_code=409)

    if readiness.get(
        "usable_package_description",
        readiness.get("product_description_ready"),
    ) is not True:
        raise SpecialOfferCheckoutError(
            PACKAGE_DESCRIPTION_NOT_CURRENT,
            status_code=409,
        )

    if (
        readiness.get("usable_selected_key_art", readiness.get("image_current"))
        is not True
        or readiness.get("usable_customer_composite", readiness.get("image_current"))
        is not True
        or readiness.get("active_output_id") is None
        or readiness.get("active_media_asset_id") is None
    ):
        raise SpecialOfferCheckoutError(IMAGE_NOT_CURRENT, status_code=409)

    commerce_mapping_current = readiness.get("commerce_mapping_current")
    if commerce_mapping_current is None:
        commerce_mapping_current = prepared_state_hash == state_hash
    if commerce_mapping_current is not True:
        raise SpecialOfferCheckoutError(OFFER_STATE_STALE, status_code=409)

    stripe_product_id = _required_text(
        readiness.get("stripe_product_id"),
        OFFER_MAPPING_MISSING,
    )
    stripe_price_id = _required_text(
        readiness.get("active_stripe_price_id"),
        OFFER_MAPPING_MISSING,
    )
    if readiness.get("sellable") is not True:
        raise SpecialOfferCheckoutError(OFFER_NOT_SELLABLE, status_code=409)
    if readiness.get("checkout_ready") is not True:
        raise SpecialOfferCheckoutError(OFFER_CHECKOUT_NOT_READY, status_code=409)

    snapshot_courses = _snapshot_courses_for_offer(offer, course_rows)
    if not special_offer_checkout_availability.is_special_offer_checkout_available(
        readiness
    ):
        raise SpecialOfferCheckoutError(COMMERCE_NOT_ENABLED, status_code=409)

    snapshot_signature = _special_offer_snapshot_signature(snapshot_courses)
    return _CheckoutSubject(
        special_offer_id=str(getattr(offer, "id")),
        teacher_id=str(readiness.get("teacher_id") or getattr(offer, "teacher_id")),
        amount_cents=int(
            readiness.get("price_amount_cents") or offer.price_amount_cents
        ),
        currency=str(readiness.get("price_currency") or offer.price_currency).lower(),
        stripe_product_id=stripe_product_id,
        stripe_price_id=stripe_price_id,
        state_hash=state_hash,
        prepared_state_hash=prepared_state_hash,
        snapshot_courses=snapshot_courses,
        snapshot_signature=snapshot_signature,
    )


def _snapshot_courses_for_offer(
    offer: Any,
    course_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    expected_courses = sorted(
        list(getattr(offer, "courses", []) or []),
        key=lambda course: int(getattr(course, "position", 0)),
    )
    rows_by_id = {
        str(row.get("course_id") or "").strip(): row
        for row in course_rows
        if str(row.get("course_id") or "").strip()
    }
    if not expected_courses or len(rows_by_id) != len(expected_courses):
        raise SpecialOfferCheckoutError(INCLUDED_COURSES_NOT_READY, status_code=409)

    snapshot_courses: list[dict[str, Any]] = []
    seen_positions: set[int] = set()
    for expected_position, course in enumerate(expected_courses, start=1):
        course_id = str(getattr(course, "course_id") or "").strip()
        row = rows_by_id.get(course_id)
        if row is None:
            raise SpecialOfferCheckoutError(INCLUDED_COURSES_NOT_READY, status_code=409)
        position = int(row.get("position") or 0)
        if position != expected_position or position in seen_positions:
            raise SpecialOfferCheckoutError(INCLUDED_COURSES_NOT_READY, status_code=409)
        seen_positions.add(position)
        title = _required_text(row.get("title"), INCLUDED_COURSES_NOT_READY)
        snapshot_courses.append(
            {
                "course_id": course_id,
                "position": position,
                "course_title": title,
            }
        )
    return snapshot_courses


def _special_offer_snapshot_signature(
    snapshot_courses: Sequence[Mapping[str, Any]],
) -> str:
    payload = [
        {
            "course_id": str(row["course_id"]),
            "course_title": str(row["course_title"]),
            "position": int(row["position"]),
        }
        for row in sorted(snapshot_courses, key=lambda item: int(item["position"]))
    ]
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _checkout_metadata(
    subject: _CheckoutSubject,
    *,
    user_id: str,
    stripe_mode: str,
) -> dict[str, str]:
    return {
        "checkout_type": "special_offer",
        "special_offer_id": subject.special_offer_id,
        "user_id": user_id,
        "teacher_id": subject.teacher_id,
        "price_id": subject.stripe_price_id,
        "state_hash": subject.state_hash,
        "prepared_state_hash": subject.prepared_state_hash,
        "snapshot_signature": subject.snapshot_signature,
        "course_count": str(len(subject.snapshot_courses)),
        "stripe_mode": stripe_mode,
        "idempotency_key_authority": "checkout_order",
        "product_key": f"special_offer:{subject.special_offer_id}:purchase",
    }


def _require_stripe_context() -> stripe_mode.StripeContext:
    try:
        context = stripe_mode.resolve_stripe_context()
    except stripe_mode.StripeConfigurationError as exc:
        raise SpecialOfferCheckoutError(
            CHECKOUT_PROVIDER_UNAVAILABLE,
            status_code=503,
        ) from exc
    return context


def _order_metadata(order: Mapping[str, Any]) -> Mapping[str, Any]:
    metadata = order.get("metadata")
    return metadata if isinstance(metadata, Mapping) else {}


@dataclass(frozen=True)
class SavedCheckoutSession:
    """Stripe's word on the session an order saved, read before it is handed out."""

    session_id: str
    status: str | None
    payment_status: str | None
    url: str | None
    payment_intent: str | None
    client_reference_id: str | None

    @property
    def payable(self) -> bool:
        return self.status == "open"


def saved_checkout_session_id(order: Mapping[str, Any]) -> str | None:
    metadata = _order_metadata(order)
    return _optional_text(order.get("stripe_checkout_id")) or _optional_text(
        metadata.get("stripe_checkout_id")
    )


async def read_saved_checkout_session(
    order: Mapping[str, Any],
) -> SavedCheckoutSession | None:
    session_id = saved_checkout_session_id(order)
    if session_id is None:
        return None
    context = _require_stripe_context()
    try:
        session = await run_in_threadpool(
            lambda: stripe_account_guard.call(context, stripe.checkout.Session.retrieve, session_id)
        )
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        logger.warning(
            "checkout_saved_session_unreadable type=%s", exc.__class__.__name__
        )
        raise SpecialOfferCheckoutError(
            CHECKOUT_SESSION_UNVERIFIED,
            status_code=502,
        ) from exc
    return SavedCheckoutSession(
        session_id=session_id,
        status=_optional_text(session.get("status")),
        payment_status=_optional_text(session.get("payment_status")),
        url=_optional_text(session.get("url"))
        or _optional_text(_order_metadata(order).get("stripe_checkout_url")),
        payment_intent=_optional_text(session.get("payment_intent")),
        client_reference_id=_optional_text(session.get("client_reference_id")),
    )


async def hand_out_open_session(
    order: Mapping[str, Any],
    saved: SavedCheckoutSession,
) -> CheckoutCreateResponse:
    """The response for a session Stripe says is open; the order learns the
    link if it had not saved it. A session naming another order (a mis-written
    reference) is never handed out: it carries that order's amount and buyer."""
    if saved.url is None:
        raise SpecialOfferCheckoutError(
            CHECKOUT_SESSION_INVALID,
            status_code=409,
        )
    if saved.client_reference_id not in (None, str(order["id"])):
        logger.warning(
            "checkout_saved_session_names_another_order order_id=%s", order["id"]
        )
        raise SpecialOfferCheckoutError(
            CHECKOUT_SESSION_INVALID,
            status_code=409,
        )
    metadata = _order_metadata(order)
    if (
        _optional_text(metadata.get("stripe_checkout_url")) != saved.url
        or _optional_text(order.get("stripe_checkout_id")) != saved.session_id
    ):
        await repositories.set_order_checkout_reference(
            order_id=order["id"],
            checkout_id=saved.session_id,
            payment_intent=saved.payment_intent,
            metadata_patch={
                "stripe_checkout_id": saved.session_id,
                "stripe_checkout_url": saved.url,
            },
        )
    return CheckoutCreateResponse(
        url=saved.url,
        session_id=saved.session_id,
        order_id=str(order["id"]),
    )


async def _resume_saved_checkout_session(
    order: Mapping[str, Any],
) -> tuple[CheckoutCreateResponse | None, str | None]:
    """What the saved session allows: (the same session, None) while Stripe
    says it is open; (None, None) when the order saved none; (None, its id)
    when it ran out, so a new one replaces it on this order. A complete
    session is a payment being or already made: never a new session."""
    saved = await read_saved_checkout_session(order)
    if saved is None:
        return None, None
    if saved.payable:
        return await hand_out_open_session(order, saved), None
    if saved.status == "expired":
        return None, saved.session_id
    if saved.status == "complete":
        raise SpecialOfferCheckoutError(
            CHECKOUT_PAYMENT_PROCESSING,
            status_code=409,
        )
    raise SpecialOfferCheckoutError(
        CHECKOUT_SESSION_INVALID,
        status_code=409,
    )


def _replacement_idempotency_parts(replaced_session_id: str | None) -> list[str]:
    """Stripe keeps an idempotency key as long as it keeps a session: a new
    session on the same order needs a key the replaced one never had."""
    return [f"replaces:{replaced_session_id}"] if replaced_session_id else []


def _replacement_metadata(replaced_session_id: str | None) -> dict[str, str]:
    return (
        {"replaced_stripe_checkout_id": replaced_session_id}
        if replaced_session_id
        else {}
    )


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _required_text(
    value: Any,
    error_code: str,
    *,
    status_code: int = 409,
) -> str:
    text = _optional_text(value)
    if text is None:
        raise SpecialOfferCheckoutError(error_code, status_code=status_code)
    return text


__all__ = [
    "CHECKOUT_CUSTOMER_FAILED",
    "CHECKOUT_ORDER_FAILED",
    "CHECKOUT_PAYMENT_PROCESSING",
    "CHECKOUT_PROVIDER_UNAVAILABLE",
    "CHECKOUT_SESSION_CREATE_FAILED",
    "CHECKOUT_SESSION_INVALID",
    "CHECKOUT_SESSION_UNVERIFIED",
    "COMMERCE_NOT_ENABLED",
    "IMAGE_NOT_CURRENT",
    "INCLUDED_COURSES_NOT_READY",
    "INVALID_REQUEST_SHAPE",
    "OFFER_CHECKOUT_NOT_READY",
    "OFFER_MAPPING_MISSING",
    "OFFER_NOT_ACTIVE",
    "OFFER_NOT_FOUND",
    "OFFER_NOT_PREPARED",
    "OFFER_NOT_SELLABLE",
    "OFFER_STATE_STALE",
    "PACKAGE_DESCRIPTION_NOT_CURRENT",
    "SpecialOfferCheckoutError",
    "SpecialOfferClosedError",
    "create_checkout_session",
]
