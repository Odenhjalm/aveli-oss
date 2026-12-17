from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping
from uuid import UUID

from psycopg.errors import SerializationFailure

from ..db import pool
from ..repositories import checkout_attempts as checkout_attempts_repo
from ..repositories import course_enrollments
from ..repositories import memberships as memberships_repo
from ..repositories import membership_support as membership_support_repo
from ..repositories import orders as orders_repo
from ..repositories import payments as payments_repo
from . import acquisition_intent_service
from . import intro_completion_special_offer_checkout_eligibility as intro_checkout_eligibility
from . import membership_grant_service, welcome_email_service
from .onboarding_state import sync_onboarding_state

logger = logging.getLogger(__name__)

FULFILLED = "fulfilled"
SPECIAL_OFFER_CHECKOUT_TYPE = "special_offer"
SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE = "special_offer_acquisition"
SPECIAL_OFFER_ACQUISITION_MEMBERSHIP_FLOW = "special_offer_acquisition"
# Grant the package month as membership time on delivery.
SPECIAL_OFFER_ACQUISITION_MEMBERSHIP_DAYS = 30
ACQUISITION_MEMBERSHIP_GRANT_STEP = "acquisition_intent_membership_granted"
SPECIAL_OFFER_PRODUCT_KEY_PREFIX = "special_offer:"
SAFE_SPECIAL_OFFER_FULFILLMENT_ERROR = (
    "Betalningen är registrerad, men kurserna kunde inte aktiveras ännu."
)


class SpecialOfferCheckoutValidationError(RuntimeError):
    pass


class SpecialOfferFulfillmentError(RuntimeError):
    pass


def _metadata(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    metadata = payload.get("metadata")
    return metadata if isinstance(metadata, Mapping) else {}


def is_special_offer_checkout_session(payload: Mapping[str, Any]) -> bool:
    metadata = _metadata(payload)
    checkout_type = str(metadata.get("checkout_type") or "").strip().lower()
    product_key = str(metadata.get("product_key") or "").strip()
    return metadata.get('terms_version')=='education_package_v3' or checkout_type in {
        SPECIAL_OFFER_CHECKOUT_TYPE,
        SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE,
    } or product_key.startswith(SPECIAL_OFFER_PRODUCT_KEY_PREFIX)


async def ensure_completed_event_effect_applied(event: Mapping[str, Any]) -> bool:
    event_type = event.get("type")
    if event_type not in {
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
    }:
        return False

    data = event.get("data")
    data_object = data.get("object") if isinstance(data, Mapping) else None
    if not isinstance(data_object, Mapping):
        raise SpecialOfferCheckoutValidationError(
            "Checkout-session saknas i webhook-event"
        )
    if not is_special_offer_checkout_session(data_object):
        return False

    event_id = event.get("id")
    await handle_checkout_session_completion(
        data_object,
        str(event_type),
        stripe_event_id=str(event_id) if event_id else None,
    )
    return True


async def handle_checkout_session_completion(
    payload: Mapping[str, Any],
    event_type: str,
    *,
    stripe_event_id: str | None = None,
    conn: Any | None = None,
) -> dict[str, str | int]:
    result = await _settle_checkout_session_completion(
        payload,
        event_type,
        stripe_event_id=stripe_event_id,
        conn=conn,
    )
    # Settlement is committed; the checkout attempt follows its paid order. A
    # replay of the event lands here too, so an attempt left open is healed.
    await _mark_checkout_attempt_paid(
        order_id=str(result["order_id"]),
        session=payload,
        event_type=event_type,
        stripe_event_id=stripe_event_id,
    )
    return result


async def handle_checkout_session_expired(
    payload: Mapping[str, Any],
    *,
    stripe_event_id: str | None = None,
    conn: Any | None = None,
) -> dict[str, str]:
    session_id = _required_text(payload.get("id"), "Checkout-session saknar id")
    outcome = _checkout_outcome(
        session=payload,
        event_type="checkout.session.expired",
        stripe_event_id=stripe_event_id,
    )

    async def _execute(active_conn: Any) -> dict[str, str]:
        try:
            attempt = await checkout_attempts_repo.get_attempt_by_stripe_checkout_id(
                session_id, conn=active_conn
            )
            if (
                attempt is None
                or attempt.get("runtime_channel")
                != checkout_attempts_repo.SPECIAL_OFFER_RUNTIME_CHANNEL
                or not str(attempt.get("product_key") or "").startswith(
                    SPECIAL_OFFER_PRODUCT_KEY_PREFIX
                )
            ):
                await active_conn.commit()
                logger.info("special_offer_checkout_expired_without_attempt")
                return {"status": "ignored"}
            if not _session_names_attempt(payload, attempt):
                # A contradictory event is kept by the event ledger; the
                # attempt is not changed on the strength of it.
                await active_conn.commit()
                logger.warning(
                    "special_offer_checkout_expired_attempt_mismatch attempt_id=%s",
                    attempt.get("id"),
                )
                return {"status": "ignored"}
            status = "unchanged"
            if attempt.get("order_id") is not None and (
                await checkout_attempts_repo.mark_special_offer_attempt_paid_applied(
                    order_id=attempt["order_id"],
                    stripe_checkout_id=session_id,
                    metadata=outcome,
                    conn=active_conn,
                )
            ):
                status = "paid_applied"
            elif await checkout_attempts_repo.mark_special_offer_attempt_expired(
                stripe_checkout_id=session_id,
                metadata=outcome,
                conn=active_conn,
            ):
                status = "expired"
            await active_conn.commit()
            return {"status": status}
        except BaseException:
            await active_conn.rollback()
            raise

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def handle_checkout_session_async_payment_failed(
    payload: Mapping[str, Any],
    *,
    stripe_event_id: str | None = None,
    conn: Any | None = None,
) -> dict[str, str]:
    session_id = _required_text(payload.get("id"), "Checkout-session saknar id")
    event_type = "checkout.session.async_payment_failed"
    outcome = _checkout_outcome(
        session=payload,
        event_type=event_type,
        stripe_event_id=stripe_event_id,
    )

    async def _execute(active_conn: Any) -> dict[str, str]:
        try:
            attempt = await checkout_attempts_repo.get_attempt_by_stripe_checkout_id(
                session_id, conn=active_conn
            )
            if (
                attempt is None
                or attempt.get("runtime_channel")
                != checkout_attempts_repo.SPECIAL_OFFER_RUNTIME_CHANNEL
                or not str(attempt.get("product_key") or "").startswith(
                    SPECIAL_OFFER_PRODUCT_KEY_PREFIX
                )
            ):
                await active_conn.commit()
                logger.info("special_offer_checkout_async_payment_failed_without_attempt")
                return {"status": "ignored"}
            if not _session_names_attempt(payload, attempt):
                await active_conn.commit()
                logger.warning(
                    "special_offer_checkout_async_payment_failed_attempt_mismatch "
                    "attempt_id=%s",
                    attempt.get("id"),
                )
                return {"status": "ignored"}
            order = (
                await orders_repo.get_order(attempt["order_id"], conn=active_conn)
                if attempt.get("order_id") is not None
                else None
            )
            if order is not None and str(order.get("status") or "") in {
                "paid",
                "refunded",
            }:
                await active_conn.commit()
                logger.warning(
                    "special_offer_checkout_async_payment_failed_on_paid_order "
                    "attempt_id=%s order_id=%s",
                    attempt.get("id"),
                    order.get("id"),
                )
                return {"status": "ignored"}
            closed = await checkout_attempts_repo.mark_special_offer_attempt_expired(
                stripe_checkout_id=session_id,
                metadata=outcome,
                conn=active_conn,
            )
            await active_conn.commit()
            if closed is None:
                return {"status": "unchanged"}
            logger.info(
                "special_offer_checkout_async_payment_failed_attempt_closed "
                "attempt_id=%s order_id=%s",
                attempt.get("id"),
                attempt.get("order_id"),
            )
            return {"status": "expired"}
        except BaseException:
            await active_conn.rollback()
            raise

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


def _checkout_outcome(
    *,
    session: Mapping[str, Any],
    event_type: str,
    stripe_event_id: str | None,
) -> dict[str, Any]:
    return {
        "checkout_outcome": {
            "version": 1,
            "source": "stripe_webhook",
            "event_type": event_type,
            "event_id": stripe_event_id,
            "session_id": _optional_text(session.get("id")),
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }
    }


def _session_names_attempt(
    session: Mapping[str, Any], attempt: Mapping[str, Any]
) -> bool:
    """The session's own references, where present, must name this attempt."""
    metadata = _metadata(session)
    named_attempt = _optional_text(metadata.get("checkout_attempt_id"))
    named_order = _optional_text(
        metadata.get("order_id") or session.get("client_reference_id")
    )
    return (named_attempt is None or named_attempt == str(attempt.get("id"))) and (
        named_order is None or named_order == str(attempt.get("order_id"))
    )


async def _mark_checkout_attempt_paid(
    *,
    order_id: str,
    session: Mapping[str, Any],
    event_type: str,
    stripe_event_id: str | None,
) -> None:
    session_id = _optional_text(session.get("id"))
    if session_id is None:
        return
    try:
        async with pool.connection() as active_conn:  # type: ignore[attr-defined]
            try:
                await checkout_attempts_repo.mark_special_offer_attempt_paid_applied(
                    order_id=order_id,
                    stripe_checkout_id=session_id,
                    metadata=_checkout_outcome(
                        session=session,
                        event_type=event_type,
                        stripe_event_id=stripe_event_id,
                    ),
                    conn=active_conn,
                )
                await active_conn.commit()
            except BaseException:
                await active_conn.rollback()
                raise
    except Exception as exc:
        logger.warning(
            "special_offer_checkout_attempt_paid_mark_failed type=%s",
            type(exc).__name__,
        )


async def _settle_checkout_session_completion(
    payload: Mapping[str, Any],
    event_type: str,
    *,
    stripe_event_id: str | None = None,
    conn: Any | None = None,
) -> dict[str, str | int]:
    order = await _resolve_checkout_order(payload, event_type, conn=conn)
    metadata = _metadata(order)
    if 'education_package_terms' in metadata:
        from .payment_settlement import settle_verified_education_checkout
        return await settle_verified_education_checkout(order_id=str(order['id']),user_id=str(order['user_id']),
            session=payload,event_id=stripe_event_id,conn=conn)
    if "special_offer_composition" in metadata or "special_offer_fulfillment" in metadata:
        return await _handle_fixed_model_completion(
            order=order, session=payload, event_type=event_type,
            stripe_event_id=stripe_event_id, conn=conn,
        )
    validated = await _validate_special_offer_checkout_session(
        order=order,
        session=payload,
        conn=conn,
    )
    if validated["checkout_type"] == SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE:
        return await _handle_acquisition_checkout_session_completion(
            order=order,
            validated=validated,
            session=payload,
            event_type=event_type,
            stripe_event_id=stripe_event_id,
            conn=conn,
        )

    async def _execute(active_conn: Any) -> dict[str, str | int]:
        try:
            await course_enrollments.prepare_order_enrollment_mutation(
                conn=active_conn, user_id=str(order["user_id"]),
                order_id=str(validated["order_id"]), order_type="special_offer",
            )
            locked_order = await orders_repo.get_order_for_update(
                validated["order_id"],
                conn=active_conn,
            )
            if locked_order is None:
                raise SpecialOfferCheckoutValidationError(
                    "Checkout-sessionens order hittades inte"
                )

            locked_validated = await _validate_special_offer_checkout_session(
                order=locked_order,
                session=payload,
                conn=active_conn,
            )

            newly_paid = str(locked_order.get("status") or "").strip().lower() != "paid"
            if not newly_paid:
                updated_order = dict(locked_order)
                await _repair_missing_payment_record(
                    validated=locked_validated,
                    session=payload,
                    event_type=event_type,
                    conn=active_conn,
                )
            else:
                existing_payment = (
                    await payments_repo.get_payment_for_order_by_reference(
                        locked_validated["order_id"],
                        str(locked_validated["payment_intent"]),
                        status="paid",
                        conn=active_conn,
                    )
                )
                if existing_payment is not None:
                    raise SpecialOfferFulfillmentError(
                        SAFE_SPECIAL_OFFER_FULFILLMENT_ERROR
                    )
                updated_order = await _settle_special_offer_order(
                    order=locked_order,
                    validated=locked_validated,
                    session=payload,
                    event_type=event_type,
                    conn=active_conn,
                )
            await _consume_intro_completion_eligibility_if_present(
                validated=locked_validated,
                session=payload,
                conn=active_conn,
            )

            fulfillment = await _fulfill_special_offer_order(
                order=updated_order,
                conn=active_conn,
                send_welcome=newly_paid,
            )
            await active_conn.commit()
            return {
                "status": FULFILLED,
                "order_id": str(updated_order["id"]),
                "created_count": int(fulfillment["created_count"]),
                "existing_count": int(fulfillment["existing_count"]),
            }
        except SpecialOfferCheckoutValidationError:
            await active_conn.rollback()
            raise
        except SpecialOfferFulfillmentError:
            await active_conn.rollback()
            raise
        except Exception as exc:
            await active_conn.rollback()
            logger.exception(
                "Special Offer checkout fulfillment failed; checkout=%s event=%s stripe_event=%s",
                payload.get("id"),
                event_type,
                stripe_event_id,
            )
            raise SpecialOfferFulfillmentError(
                SAFE_SPECIAL_OFFER_FULFILLMENT_ERROR
            ) from exc

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def _handle_acquisition_checkout_session_completion(
    *,
    order: Mapping[str, Any],
    validated: Mapping[str, str | int],
    session: Mapping[str, Any],
    event_type: str,
    stripe_event_id: str | None,
    conn: Any | None = None,
) -> dict[str, str | int]:
    legacy_subscription_id = _optional_text(validated.get("subscription_id"))
    user_id = _required_uuid_text(order.get("user_id"), "Ordern saknar användare")

    async def _execute(active_conn: Any) -> dict[str, str | int]:
        month_grant: dict[str, Any] | None = None
        try:
            await course_enrollments.prepare_order_enrollment_mutation(
                conn=active_conn, user_id=user_id,
                order_id=str(validated["order_id"]), order_type="special_offer",
            )
            locked_order = await orders_repo.get_order_for_update(
                validated["order_id"],
                conn=active_conn,
            )
            if locked_order is None:
                raise SpecialOfferCheckoutValidationError(
                    "Checkout-sessionens order hittades inte"
                )
            locked_validated = await _validate_special_offer_checkout_session(
                order=locked_order,
                session=session,
                conn=active_conn,
            )
            if (
                locked_validated["checkout_type"]
                != SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE
            ):
                raise SpecialOfferCheckoutValidationError(
                    "Checkout-sessionens typ är ogiltig"
                )

            newly_paid = str(locked_order.get("status") or "").strip().lower() != "paid"
            if not newly_paid:
                updated_order = dict(locked_order)
                await _repair_missing_payment_record(
                    validated=locked_validated,
                    session=session,
                    event_type=event_type,
                    conn=active_conn,
                )
            else:
                existing_payment = (
                    await payments_repo.get_payment_for_order_by_reference(
                        locked_validated["order_id"],
                        str(locked_validated["payment_intent"]),
                        status="paid",
                        conn=active_conn,
                    )
                )
                if existing_payment is not None:
                    raise SpecialOfferFulfillmentError(
                        SAFE_SPECIAL_OFFER_FULFILLMENT_ERROR
                    )
                updated_order = await _settle_special_offer_order(
                    order=locked_order,
                    validated=locked_validated,
                    session=session,
                    event_type=event_type,
                    conn=active_conn,
                )
            await _consume_intro_completion_eligibility_if_present(
                validated=locked_validated,
                session=session,
                conn=active_conn,
            )

            effective_at = _to_datetime(session.get("created")) or datetime.now(
                timezone.utc
            )
            if legacy_subscription_id:
                expires_at = _acquisition_membership_expires_at(
                    session
                ) or effective_at + timedelta(
                    days=SPECIAL_OFFER_ACQUISITION_MEMBERSHIP_DAYS
                )
                await memberships_repo.upsert_membership_record(
                    user_id,
                    status="active",
                    effective_at=effective_at,
                    expires_at=expires_at,
                    canceled_at=None,
                    ended_at=None,
                    source="purchase",
                    provider="stripe",
                    provider_customer_id=_optional_text(session.get("customer")),
                    provider_subscription_id=legacy_subscription_id,
                    conn=active_conn,
                )
                await membership_support_repo.insert_billing_log(
                    user_id=user_id,
                    step=ACQUISITION_MEMBERSHIP_GRANT_STEP,
                    info={
                        "checkout_type": SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE,
                        "order_id": str(updated_order["id"]),
                        "checkout_id": str(locked_validated["checkout_id"]),
                        "subscription_id": legacy_subscription_id,
                        "special_offer_id": str(updated_order["special_offer_id"]),
                        "acquisition_intent_id": _metadata(session).get(
                            "acquisition_intent_id"
                        ),
                        "expires_at": expires_at.isoformat(),
                        "membership_form": "legacy_subscription_session",
                    },
                    conn=active_conn,
                )
            else:
                month_grant = await _grant_acquisition_membership_month(
                    user_id=user_id,
                    order=updated_order,
                    validated=locked_validated,
                    session=session,
                    effective_at=effective_at,
                    conn=active_conn,
                )

            fulfillment = await _fulfill_special_offer_order(
                order=updated_order,
                conn=active_conn,
                send_welcome=newly_paid,
            )
            await membership_support_repo.insert_billing_log(
                user_id=user_id,
                step="acquisition_intent_package_granted",
                info={
                    "checkout_type": SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE,
                    "order_id": str(updated_order["id"]),
                    "checkout_id": str(locked_validated["checkout_id"]),
                    "subscription_id": legacy_subscription_id,
                    "special_offer_id": str(updated_order["special_offer_id"]),
                    "acquisition_intent_id": _metadata(session).get(
                        "acquisition_intent_id"
                    ),
                    "created_count": int(fulfillment["created_count"]),
                    "existing_count": int(fulfillment["existing_count"]),
                },
                conn=active_conn,
            )
            if newly_paid:
                await welcome_email_service.queue_welcome_email(
                    user_id=user_id,
                    variant="member",
                    order_id=str(updated_order["id"]),
                    conn=active_conn,
                )
            await active_conn.commit()
            if month_grant is not None and month_grant["defer_billing"]:
                # Apply the alternative timing rule after commit, separately from any time extension.
                from . import subscription_service

                await subscription_service.defer_membership_billing_until(
                    user_id,
                    month_grant["granted_end"],
                    membership_before_grant=month_grant["membership_before"],
                )
            await sync_onboarding_state(user_id)
            await acquisition_intent_service.mark_membership_active_by_order(
                order_id=str(updated_order["id"]),
                user_id=user_id,
            )
            return {
                "status": FULFILLED,
                "order_id": str(updated_order["id"]),
                "created_count": int(fulfillment["created_count"]),
                "existing_count": int(fulfillment["existing_count"]),
            }
        except SpecialOfferCheckoutValidationError:
            await active_conn.rollback()
            raise
        except SpecialOfferFulfillmentError:
            await active_conn.rollback()
            raise
        except Exception as exc:
            await active_conn.rollback()
            logger.exception(
                "Special Offer acquisition fulfillment failed; checkout=%s event=%s stripe_event=%s",
                session.get("id"),
                event_type,
                stripe_event_id,
            )
            raise SpecialOfferFulfillmentError(
                SAFE_SPECIAL_OFFER_FULFILLMENT_ERROR
            ) from exc

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def _grant_acquisition_membership_month(
    *,
    user_id: str,
    order: Mapping[str, Any],
    validated: Mapping[str, str | int],
    session: Mapping[str, Any],
    effective_at: datetime,
    conn: Any,
) -> dict[str, Any]:
    order_id = str(order["id"])
    identity = {"order_id": order_id}
    before = await memberships_repo.get_membership_for_update(user_id, conn=conn)
    row = dict(before or {})
    base_info = {
        "checkout_type": SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE,
        "order_id": order_id,
        "checkout_id": str(validated["checkout_id"]),
        "special_offer_id": str(order["special_offer_id"]),
        "acquisition_intent_id": _metadata(session).get("acquisition_intent_id"),
        "membership_form": "one_payment_month_extension",
    }
    duplicate = await membership_support_repo.has_membership_grant(
        user_id=user_id, source="purchase", identity=identity, conn=conn,
    )
    if duplicate:
        await membership_support_repo.insert_billing_log(
            user_id=user_id,
            step="acquisition_membership_month_already_granted",
            info=base_info,
            conn=conn,
        )
        return {"applied": False, "defer_billing": False, "membership_before": before}

    original_end = effective_at + timedelta(days=SPECIAL_OFFER_ACQUISITION_MEMBERSHIP_DAYS)
    status_before = str(row.get("status") or "").strip().lower()
    source_before = str(row.get("source") or "").strip().lower()
    current_end = memberships_repo._as_datetime(row.get("expires_at"))
    unlimited_active = bool(row) and status_before == "active" and current_end is None
    if unlimited_active and source_before != "free":
        await membership_support_repo.insert_billing_log(
            user_id=user_id,
            step="acquisition_membership_month_unlimited_row_kept",
            info={**base_info, "source": source_before, "membership_id": str(row.get("membership_id") or "")},
            conn=conn,
        )
        return {"applied": False, "defer_billing": False, "membership_before": before}

    if unlimited_active:
        application = membership_grant_service.MembershipTimeApplication(
            granted_end=original_end,
            defer_billing=False,
            time_application="tier_upgrade_from_free",
            previous_end=None,
        )
    else:
        application = membership_grant_service.resolve_membership_time_application(
            before,
            original_start=effective_at,
            original_end=original_end,
        )

    from . import subscription_service

    stripe_reference = bool(
        row
        and subscription_service._canonical_membership_provider(row) == "stripe"
        and row.get("provider_subscription_id")
    )
    stopped_subscription = bool(
        stripe_reference
        and (
            status_before == "canceled"
            or row.get("canceled_at") is not None
            or row.get("ended_at") is not None
        )
    )
    keep_provider_identity = application.defer_billing or stopped_subscription
    granted_status = (
        "canceled" if status_before == "canceled" or stopped_subscription else "active"
    )
    write_kwargs: dict[str, Any] = {
        "status": granted_status,
        "effective_at": effective_at,
        "expires_at": application.granted_end,
        "canceled_at": row.get("canceled_at"),
        "ended_at": row.get("ended_at"),
        "source": "purchase",
        "conn": conn,
    }
    if not keep_provider_identity:
        # Record the provider and customer on the payment because no subscription exists.
        write_kwargs.update(
            provider="stripe",
            provider_customer_id=_optional_text(session.get("customer")),
            provider_subscription_id=None,
        )
    membership = await memberships_repo.upsert_membership_record(user_id, **write_kwargs)
    resulting_end = memberships_repo._as_datetime(membership.get("expires_at"))
    await membership_support_repo.insert_billing_log(
        user_id=user_id,
        step=ACQUISITION_MEMBERSHIP_GRANT_STEP,
        info={
            **base_info,
            "source": "purchase",
            "membership_id": str(membership.get("membership_id") or ""),
            "effective_at": effective_at.isoformat(),
            "expires_at": original_end.isoformat(),
            "granted_expires_at": resulting_end.isoformat() if resulting_end else None,
            "previous_expires_at": (
                application.previous_end.isoformat() if application.previous_end else None
            ),
            "time_application": application.time_application,
            "provider_identity_kept": keep_provider_identity,
        },
        conn=conn,
    )
    return {
        "applied": True,
        "defer_billing": application.defer_billing,
        "granted_end": application.granted_end,
        "time_application": application.time_application,
        "membership_before": before,
    }


async def _resolve_checkout_order(
    session: Mapping[str, Any],
    event_type: str,
    *,
    conn: Any | None = None,
) -> dict[str, Any]:
    metadata = _metadata(session)
    checkout_id = _optional_text(session.get("id"))
    if checkout_id:
        order = await orders_repo.get_order_by_checkout_id(checkout_id, conn=conn)
        if order is not None:
            return order

    order_id = metadata.get("order_id") or session.get("client_reference_id")
    if not order_id:
        logger.warning(
            "Special Offer checkout session missing order_id; checkout=%s event=%s",
            checkout_id,
            event_type,
        )
        raise SpecialOfferCheckoutValidationError(
            "Checkout session saknar orderkoppling"
        )
    normalized_order_id = _required_uuid_text(
        order_id,
        "Checkout-sessionens orderkoppling är ogiltig",
    )
    order = await orders_repo.get_order(normalized_order_id, conn=conn)
    if order is None:
        raise SpecialOfferCheckoutValidationError(
            "Checkout-sessionens order hittades inte"
        )

    order_checkout_id = _optional_text(order.get("stripe_checkout_id"))
    if checkout_id and order_checkout_id and checkout_id != order_checkout_id:
        raise SpecialOfferCheckoutValidationError(
            "Checkout-sessionens orderkoppling är ogiltig"
        )
    return order


async def _validate_special_offer_checkout_session(
    *,
    order: Mapping[str, Any],
    session: Mapping[str, Any],
    conn: Any | None = None,
) -> dict[str, str | int]:
    metadata = _metadata(session)
    order_metadata = _metadata(order)

    order_id = _required_uuid_text(
        order.get("id"),
        "Checkout-sessionens orderkoppling är ogiltig",
    )
    session_order_id = _required_uuid_text(
        metadata.get("order_id") or session.get("client_reference_id"),
        "Checkout session saknar orderkoppling",
    )
    if session_order_id != order_id:
        raise SpecialOfferCheckoutValidationError(
            "Checkout-sessionens orderkoppling matchar inte ordern"
        )

    checkout_id = _required_text(session.get("id"), "Checkout-session saknar id")
    order_checkout_id = _required_text(
        order.get("stripe_checkout_id"),
        "Ordern saknar checkout-koppling",
    )
    if order_checkout_id != checkout_id:
        raise SpecialOfferCheckoutValidationError(
            "Checkout-sessionens id matchar inte ordern"
        )

    order_type = str(order.get("order_type") or "").strip().lower()
    if order_type != SPECIAL_OFFER_CHECKOUT_TYPE:
        raise SpecialOfferCheckoutValidationError(
            "Special Offer-köpets ordertyp är ogiltig"
        )
    if (
        str(order.get("course_id") or "").strip()
        or str(order.get("bundle_id") or "").strip()
    ):
        raise SpecialOfferCheckoutValidationError(
            "Special Offer-ordern har fel produktkoppling"
        )

    checkout_type = _required_text(
        metadata.get("checkout_type"),
        "Checkout-session saknar Special Offer-typ",
    ).lower()
    if checkout_type not in {
        SPECIAL_OFFER_CHECKOUT_TYPE,
        SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE,
    }:
        raise SpecialOfferCheckoutValidationError("Checkout-sessionens typ är ogiltig")
    order_checkout_type = _required_text(
        order_metadata.get("checkout_type"),
        "Ordern saknar checkout-typ",
    ).lower()
    if order_checkout_type != checkout_type:
        raise SpecialOfferCheckoutValidationError(
            "Checkout-sessionens typ matchar inte ordern"
        )
    subscription_id = _subscription_id(session.get("subscription"))
    if checkout_type == SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE:
        _require_metadata_match(
            metadata,
            "membership_flow",
            SPECIAL_OFFER_ACQUISITION_MEMBERSHIP_FLOW,
            "Checkout-sessionens medlemskapsflöde är ogiltigt",
        )

    special_offer_id = _required_uuid_text(
        order.get("special_offer_id"),
        "Ordern saknar erbjudandekoppling",
    )
    _require_metadata_match(
        metadata,
        "special_offer_id",
        special_offer_id,
        "Checkout-sessionens erbjudande matchar inte ordern",
        uuid=True,
    )

    user_id = _required_uuid_text(order.get("user_id"), "Ordern saknar användare")
    _require_metadata_match(
        metadata,
        "user_id",
        user_id,
        "Checkout-sessionens användare matchar inte ordern",
        uuid=True,
    )

    teacher_id = _required_uuid_text(
        order_metadata.get("teacher_id"),
        "Ordern saknar lärarkoppling",
    )
    _require_metadata_match(
        metadata,
        "teacher_id",
        teacher_id,
        "Checkout-sessionens lärare matchar inte ordern",
        uuid=True,
    )

    price_id = _required_text(
        order_metadata.get("price_id"),
        "Ordern saknar prisreferens",
    )
    _require_metadata_match(
        metadata,
        "price_id",
        price_id,
        "Checkout-sessionens pris matchar inte ordern",
    )

    state_hash = _required_text(
        order_metadata.get("state_hash"),
        "Ordern saknar state_hash",
    )
    _require_metadata_match(
        metadata,
        "state_hash",
        state_hash,
        "Checkout-sessionens state_hash matchar inte ordern",
    )

    prepared_state_hash = _required_text(
        order_metadata.get("prepared_state_hash"),
        "Ordern saknar prepared_state_hash",
    )
    _require_metadata_match(
        metadata,
        "prepared_state_hash",
        prepared_state_hash,
        "Checkout-sessionens prepared_state_hash matchar inte ordern",
    )
    if prepared_state_hash != state_hash:
        raise SpecialOfferCheckoutValidationError(
            "Special Offer-orderns state_hash är inte förberedd"
        )

    snapshot_signature = _required_text(
        order_metadata.get("snapshot_signature"),
        "Ordern saknar snapshot_signature",
    )
    _require_metadata_match(
        metadata,
        "snapshot_signature",
        snapshot_signature,
        "Checkout-sessionens snapshot_signature matchar inte ordern",
    )

    course_count = _required_int(
        metadata.get("course_count"),
        "Checkout-session saknar kursantal",
    )
    order_course_count = _required_int(
        order_metadata.get("course_count"),
        "Ordern saknar kursantal",
    )
    if course_count != order_course_count:
        raise SpecialOfferCheckoutValidationError(
            "Checkout-sessionens kursantal matchar inte ordern"
        )
    await _validate_snapshot_contract(
        order_id=order_id,
        special_offer_id=special_offer_id,
        expected_state_hash=state_hash,
        expected_snapshot_signature=snapshot_signature,
        expected_course_count=course_count,
        conn=conn,
    )

    amount_cents = _required_int(
        session.get("amount_total"),
        "Checkout-session saknar betalbelopp",
    )
    order_amount = _required_int(
        order.get("amount_cents"),
        "Ordern saknar betalbelopp",
    )
    no_cost = _is_no_cost_fixed_order(order)
    if amount_cents < 0 or (amount_cents == 0 and not no_cost) or amount_cents != order_amount:
        raise SpecialOfferCheckoutValidationError(
            "Checkout-sessionens belopp matchar inte ordern"
        )

    currency = _required_text(
        session.get("currency"), "Checkout-session saknar valuta"
    ).lower()
    order_currency = _required_text(
        order.get("currency"), "Ordern saknar valuta"
    ).lower()
    if currency != order_currency:
        raise SpecialOfferCheckoutValidationError(
            "Checkout-sessionens valuta matchar inte ordern"
        )

    session_status = _optional_text(session.get("status"))
    if session_status and session_status.lower() != "complete":
        raise SpecialOfferCheckoutValidationError("Checkout-sessionen är inte slutförd")
    payment_status = _optional_text(session.get("payment_status"))
    if payment_status and payment_status.lower() != ("no_payment_required" if no_cost else "paid"):
        raise SpecialOfferCheckoutValidationError("Checkout-sessionen är inte betald")

    payment_intent = _optional_text(session.get("payment_intent"))
    if payment_intent is None and not no_cost and (
        checkout_type == SPECIAL_OFFER_CHECKOUT_TYPE or subscription_id is None
    ):
        # Use the PaymentIntent for payment-mode packages and handle legacy sessions separately.
        raise SpecialOfferCheckoutValidationError(
            "Checkout-session saknar betalningsreferens"
        )
    payment_reference = payment_intent or checkout_id
    try:
        intro_eligibility_metadata = (
            intro_checkout_eligibility.validate_settlement_metadata(
                order=order,
                session=session,
                order_metadata=order_metadata,
                session_metadata=metadata,
                order_id=order_id,
                user_id=user_id,
                special_offer_id=special_offer_id,
            )
        )
    except intro_checkout_eligibility.IntroCompletionSpecialOfferSettlementError as exc:
        raise SpecialOfferCheckoutValidationError(str(exc)) from exc

    validated: dict[str, str | int] = {
        "order_id": order_id,
        "checkout_id": checkout_id,
        "payment_intent": payment_reference,
        "amount_cents": amount_cents,
        "currency": currency,
        "price_id": price_id,
        "special_offer_id": special_offer_id,
        "snapshot_signature": snapshot_signature,
        "checkout_type": checkout_type,
        "user_id": user_id,
        "subscription_id": subscription_id or "",
    }
    if intro_eligibility_metadata is not None:
        validated.update(intro_eligibility_metadata)
    return validated


async def _validate_snapshot_contract(
    *,
    order_id: str,
    special_offer_id: str,
    expected_state_hash: str,
    expected_snapshot_signature: str,
    expected_course_count: int,
    conn: Any | None,
) -> None:
    rows = await orders_repo.list_special_offer_order_courses(order_id, conn=conn)
    if len(rows) != expected_course_count or expected_course_count <= 0:
        raise SpecialOfferCheckoutValidationError(
            "Special Offer-ordern saknar giltig kurssnapshot"
        )
    positions = [int(row.get("position") or 0) for row in rows]
    if sorted(positions) != list(range(1, len(rows) + 1)):
        raise SpecialOfferCheckoutValidationError(
            "Special Offer-orderns kurssnapshot är ogiltig"
        )
    course_ids: set[str] = set()
    for row in rows:
        if (
            _required_uuid_text(
                row.get("special_offer_id"), "snapshot special_offer_id"
            )
            != special_offer_id
        ):
            raise SpecialOfferCheckoutValidationError(
                "Special Offer-orderns kurssnapshot matchar inte erbjudandet"
            )
        course_id = _required_uuid_text(row.get("course_id"), "snapshot course_id")
        if course_id in course_ids:
            raise SpecialOfferCheckoutValidationError(
                "Special Offer-orderns kurssnapshot innehåller dubbletter"
            )
        course_ids.add(course_id)
        if (
            str(row.get("special_offer_state_hash") or "").strip()
            != expected_state_hash
        ):
            raise SpecialOfferCheckoutValidationError(
                "Special Offer-orderns state_hash matchar inte kurssnapshoten"
            )
        if (
            str(row.get("snapshot_signature") or "").strip()
            != expected_snapshot_signature
        ):
            raise SpecialOfferCheckoutValidationError(
                "Special Offer-orderns snapshot_signature matchar inte kurssnapshoten"
            )


async def _settle_special_offer_order(
    *,
    order: Mapping[str, Any],
    validated: Mapping[str, str | int],
    session: Mapping[str, Any],
    event_type: str,
    conn: Any,
) -> dict[str, Any]:
    updated_order = await payments_repo.mark_order_paid(
        validated["order_id"],
        payment_intent=str(validated["payment_intent"]),
        checkout_id=str(validated["checkout_id"]),
        subscription_id=_optional_text(validated.get("subscription_id"))
        or _subscription_id(session.get("subscription")),
        customer_id=str(session.get("customer")) if session.get("customer") else None,
        conn=conn,
    )
    if updated_order is None:
        raise SpecialOfferFulfillmentError(SAFE_SPECIAL_OFFER_FULFILLMENT_ERROR)

    await payments_repo.record_payment(
        order_id=validated["order_id"],
        provider="stripe",
        provider_reference=str(validated["payment_intent"]),
        status="paid",
        amount_cents=int(validated["amount_cents"]),
        currency=str(validated["currency"]),
        metadata=_payment_metadata(
            validated=validated,
            event_type=event_type,
            existing_status=str(order.get("status") or ""),
        ),
        payload=dict(session),
        conn=conn,
    )
    return dict(updated_order)


async def _repair_missing_payment_record(
    *,
    validated: Mapping[str, str | int],
    session: Mapping[str, Any],
    event_type: str,
    conn: Any,
) -> None:
    existing_payment = await payments_repo.get_payment_for_order_by_reference(
        validated["order_id"],
        str(validated["payment_intent"]),
        status="paid",
        conn=conn,
    )
    if existing_payment is not None:
        return
    await payments_repo.record_payment(
        order_id=validated["order_id"],
        provider="stripe",
        provider_reference=str(validated["payment_intent"]),
        status="paid",
        amount_cents=int(validated["amount_cents"]),
        currency=str(validated["currency"]),
        metadata=_payment_metadata(
            validated=validated,
            event_type=event_type,
            existing_status="paid",
            repair=True,
        ),
        payload=dict(session),
        conn=conn,
    )


async def _fulfill_special_offer_order(
    *,
    order: Mapping[str, Any],
    conn: Any,
    send_welcome: bool = True,
) -> dict[str, Any]:
    try:
        fulfillment = await course_enrollments.fulfill_special_offer_order_snapshot(
            order_id=str(order["id"]),
            user_id=str(order["user_id"]),
            special_offer_id=str(order["special_offer_id"]),
            conn=conn,
        )
        course_ids = tuple(
            str(row["course_id"]) for row in fulfillment["enrollments"]
        )
        if course_ids and send_welcome:
            await welcome_email_service.queue_welcome_email(
                user_id=str(order["user_id"]),
                variant="course",
                order_id=str(order["id"]),
                course_ids=course_ids,
                conn=conn,
            )
        return fulfillment
    except SerializationFailure:
        raise
    except Exception as exc:
        raise SpecialOfferFulfillmentError(
            SAFE_SPECIAL_OFFER_FULFILLMENT_ERROR
        ) from exc


def _payment_metadata(
    *,
    validated: Mapping[str, str | int],
    event_type: str,
    existing_status: str,
    repair: bool = False,
) -> dict[str, str]:
    metadata = {
        "event": event_type,
        "checkout_id": str(validated["checkout_id"]),
        "price_id": str(validated["price_id"]),
        "special_offer_id": str(validated["special_offer_id"]),
        "snapshot_signature": str(validated["snapshot_signature"]),
        "existing_order_status": existing_status,
    }
    if repair:
        metadata["repair"] = "missing_payment_record"
    metadata.update(intro_checkout_eligibility.payment_metadata(validated))
    return metadata


async def _consume_intro_completion_eligibility_if_present(
    *,
    validated: Mapping[str, str | int],
    session: Mapping[str, Any],
    conn: Any,
) -> None:
    try:
        await intro_checkout_eligibility.consume_for_settlement(
            validated=validated,
            session=session,
            conn=conn,
        )
    except intro_checkout_eligibility.IntroCompletionSpecialOfferSettlementError as exc:
        raise SpecialOfferCheckoutValidationError(str(exc)) from exc


def _acquisition_membership_expires_at(session: Mapping[str, Any]) -> datetime | None:
    subscription = session.get("subscription")
    if isinstance(subscription, Mapping):
        return _to_datetime(
            subscription.get("current_period_end")
            or subscription.get("trial_end")
            or subscription.get("cancel_at")
        )
    subscription_details = session.get("subscription_details")
    if isinstance(subscription_details, Mapping):
        return _to_datetime(
            subscription_details.get("current_period_end")
            or subscription_details.get("trial_end")
            or subscription_details.get("cancel_at")
        )
    return _to_datetime(session.get("current_period_end") or session.get("trial_end"))


def _require_metadata_match(
    metadata: Mapping[str, Any],
    key: str,
    expected: str,
    detail: str,
    *,
    uuid: bool = False,
) -> None:
    value = metadata.get(key)
    actual = (
        _required_uuid_text(value, detail) if uuid else _required_text(value, detail)
    )
    if actual != expected:
        raise SpecialOfferCheckoutValidationError(detail)


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _subscription_id(value: Any) -> str | None:
    if isinstance(value, Mapping):
        return _optional_text(value.get("id"))
    return _optional_text(value)


def _to_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc)
    except (TypeError, ValueError, OSError):
        return None


def _required_text(value: Any, detail: str) -> str:
    text = _optional_text(value)
    if text is None:
        raise SpecialOfferCheckoutValidationError(detail)
    return text


def _required_uuid_text(value: Any, detail: str) -> str:
    raw = _required_text(value, detail)
    try:
        return str(UUID(raw))
    except ValueError as exc:
        raise SpecialOfferCheckoutValidationError(detail) from exc


def _required_int(value: Any, detail: str) -> int:
    if isinstance(value, bool) or value is None:
        raise SpecialOfferCheckoutValidationError(detail)
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise SpecialOfferCheckoutValidationError(detail) from exc


__all__ = [
    "FULFILLED",
    "SAFE_SPECIAL_OFFER_FULFILLMENT_ERROR",
    "SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE",
    "SPECIAL_OFFER_ACQUISITION_MEMBERSHIP_DAYS",
    "SPECIAL_OFFER_ACQUISITION_MEMBERSHIP_FLOW",
    "SPECIAL_OFFER_CHECKOUT_TYPE",
    "SPECIAL_OFFER_PRODUCT_KEY_PREFIX",
    "SpecialOfferCheckoutValidationError",
    "SpecialOfferFulfillmentError",
    "ensure_completed_event_effect_applied",
    "handle_checkout_session_async_payment_failed",
    "handle_checkout_session_completion",
    "handle_checkout_session_expired",
    "is_special_offer_checkout_session",
]


def _fixed_composition(order: Mapping[str, Any]) -> dict[str, Any]:
    c = _metadata(order).get("special_offer_composition")
    try:
        orders_repo.validate_special_offer_composition(c)
        bindings = {
            "buyer_user_id": str(order["user_id"]),
            "special_offer_id": str(order["special_offer_id"]),
            "total_amount_minor": order["amount_cents"],
            "currency": order["currency"],
        }
        if any(c[k] != v for k, v in bindings.items()):
            raise ValueError("Composition/order mismatch")
        metadata = _metadata(order)
        for key, field in (
            ("teacher_id", "teacher_id"),
            ("provider_price_id", "price_id"),
            ("state_hash", "state_hash"),
            ("prepared_state_hash", "prepared_state_hash"),
            ("snapshot_signature", "snapshot_signature"),
            ("acquisition_intent_id", "acquisition_intent_id"),
        ):
            if c[key] != metadata.get(field):
                raise ValueError("Composition/checkout identity mismatch")
        if metadata.get(
            "checkout_type"
        ) != SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE or str(c["course_count"]) != str(
            metadata.get("course_count")
        ):
            raise ValueError("Invalid fixed-model acquisition")
        return c
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise SpecialOfferCheckoutValidationError(
            "Ogiltig fryst paketsammansättning"
        ) from exc


def _is_no_cost_fixed_order(order: Mapping[str, Any]) -> bool:
    composition = _metadata(order).get("special_offer_composition") or {}
    return (
        composition.get("format_version") == 2
        and type(order.get("amount_cents")) is int and order["amount_cents"] == 0
        and composition.get("total_amount_minor") == 0
    )


def _fixed_settlement_reference(order, session) -> str:
    if _is_no_cost_fixed_order(order):
        reference = session.get("id")
        valid = (
            isinstance(reference, str) and reference.startswith("cs_") and len(reference) > 3
            and session.get("payment_intent") is None
            and session.get("payment_status") == "no_payment_required"
            and type(session.get("amount_total")) is int and session["amount_total"] == 0
        )
    else:
        reference = session.get("payment_intent")
        valid = (
            isinstance(reference, str) and reference.startswith("pi_") and len(reference) > 3
            and reference[3:].isascii() and reference[3:].isalnum()
        )
    if not valid:
        raise SpecialOfferCheckoutValidationError("Betalnings- eller nollbeloppsreferens saknas")
    return reference


async def _validate_fixed_settlement(order, session, *, conn):
    composition = _fixed_composition(order)
    reference = _fixed_settlement_reference(order, session)
    no_cost = _is_no_cost_fixed_order(order)
    if (
        session.get("status") != "complete"
        or session.get("payment_status") != ("no_payment_required" if no_cost else "paid")
        or session.get("mode") != "payment"
        or session.get("subscription") is not None
        or type(session.get("amount_total")) is not int
        or type(session.get("livemode")) is not bool
    ):
        raise SpecialOfferCheckoutValidationError(
            "Betalningen saknar uttryckligt giltiga avräkningsbevis"
        )
    metadata = _metadata(session)
    environment = "live" if session["livemode"] else "test"
    if environment != _metadata(order).get(
        "stripe_mode"
    ) or environment != metadata.get("stripe_mode"):
        raise SpecialOfferCheckoutValidationError(
            "Betalningens miljö matchar inte ordern"
        )
    for field, expected in {
        "provider": "stripe",
        "provider_environment": environment,
        "provider_checkout_id": session.get("id"),
        "provider_payment_reference": reference,
        "provider_customer_id": session.get("customer"),
        "provider_subscription_id": None,
    }.items():
        if order.get(field) not in (None, expected):
            raise SpecialOfferCheckoutValidationError(
                "Orderns provideridentiteter motsäger betalningen"
            )
    # Exact persisted composition is bound via the immutable order/Checkout identity;
    # STEP 2 sends no nested composition or digest to the provider.
    for key, value in composition["authorized_acquisition_context"].items():
        if metadata.get(key) != value:
            raise SpecialOfferCheckoutValidationError(
                "Betalningens köpkontext matchar inte ordern"
            )
    if session.get("client_reference_id") != str(order["id"]):
        raise SpecialOfferCheckoutValidationError("Betalningens köparorder är ogiltig")
    if order.get("stripe_payment_intent") not in (None, session.get("payment_intent")):
        raise SpecialOfferCheckoutValidationError(
            "Betalningsreferensen motsäger ordern"
        )
    if order.get("stripe_subscription_id") is not None:
        raise SpecialOfferCheckoutValidationError(
            "Paketordern har en prenumerationskoppling"
        )
    if not isinstance(session.get("customer"), str) or session["customer"] != order.get(
        "stripe_customer_id"
    ):
        raise SpecialOfferCheckoutValidationError(
            "Betalningens kundkoppling matchar inte ordern"
        )
    validated = await _validate_special_offer_checkout_session(
        order=order, session=session, conn=conn
    )
    return composition, validated, environment


async def _handle_fixed_model_completion(
    *, order, session, event_type, stripe_event_id, conn
):
    async def t1(active_conn):
        try:
            _fixed_composition(order)
            reference = _fixed_settlement_reference(order, session)
            await payments_repo.lock_special_offer_payment_reference(
                reference, conn=active_conn
            )
            locked = await orders_repo.get_fixed_special_offer_order_for_update(
                str(order["id"]), conn=active_conn
            )
            if locked is None:
                raise SpecialOfferCheckoutValidationError("Ordern saknas")
            composition = _fixed_composition(locked)
            if locked["status"] == "refunded":
                await active_conn.commit()
                return {
                    "status": "refunded",
                    "order_id": str(locked["id"]),
                    "created_count": 0,
                    "existing_count": 0,
                }
            if locked["status"] not in {"pending", "paid"}:
                raise SpecialOfferCheckoutValidationError("Ordern kan inte avräknas")
            composition, validated, environment = await _validate_fixed_settlement(
                locked, session, conn=active_conn
            )
            lookup = dict(
                order_id=str(locked["id"]),
                reference=reference,
                amount_cents=locked["amount_cents"],
                currency=locked["currency"],
                environment=environment,
                buyer_user_id=str(locked["user_id"]),
                event_id=stripe_event_id,
                conn=active_conn,
            )
            payment = await payments_repo.get_exact_special_offer_payment(**lookup)
            previous = _metadata(locked).get("special_offer_fulfillment")
            if "special_offer_fulfillment" in _metadata(locked):
                try:
                    orders_repo.validate_special_offer_fulfillment(previous, order=locked)
                except (ValueError, KeyError, TypeError) as exc:
                    if isinstance(previous, dict) and previous.get("status") == "blocked":
                        raise SpecialOfferFulfillmentError(
                            "Paketköpet kunde inte färdigbehandlas ännu."
                        ) from exc
                    raise
                if (
                    payment is None
                    or previous["payment_id"] != str(payment["id"])
                    or previous["payment_reference"] != reference
                ):
                    raise SpecialOfferCheckoutValidationError(
                        "Leveransens betalningskoppling är ogiltig"
                    )
            if payment is None:
                await payments_repo.record_payment(
                    order_id=locked["id"],
                    provider="stripe",
                    provider_reference=reference,
                    status="paid",
                    amount_cents=locked["amount_cents"],
                    currency=locked["currency"],
                    provider_environment=environment,
                    provider_event_id=stripe_event_id,
                    metadata=_payment_metadata(
                        validated=validated,
                        event_type=event_type,
                        existing_status=locked["status"],
                    ),
                    payload=dict(session),
                    conn=active_conn,
                )
                payment = await payments_repo.get_exact_special_offer_payment(**lookup)
                if payment is None:
                    raise SpecialOfferCheckoutValidationError(
                        "Betalningen kunde inte verifieras"
                    )
            if locked["status"] != "paid":
                locked = await payments_repo.mark_order_paid(
                    locked["id"],
                    payment_intent=session.get("payment_intent"),
                    checkout_id=session["id"],
                    customer_id=session["customer"],
                    provider="stripe",
                    provider_checkout_id=session["id"],
                    provider_payment_reference=reference,
                    provider_customer_id=session["customer"],
                    provider_environment=environment,
                    conn=active_conn,
                )
            if previous is None:
                receipt = dict(
                    format_version=1,
                    revision=1,
                    order_id=str(locked["id"]),
                    buyer_user_id=str(locked["user_id"]),
                    composition_digest=composition["composition_digest"],
                    status="pending",
                    payment_id=str(payment["id"]),
                    payment_reference=reference,
                    pending_since=datetime.now(timezone.utc).isoformat(),
                    blocked_at=None,
                    reason_code=None,
                    conflict_provenance=None,
                    membership_delivered=False,
                    membership_id=None,
                    membership_start=None,
                    membership_end=None,
                    courses_complete=False,
                    fulfilled_at=None,
                )
                await orders_repo.write_special_offer_fulfillment(
                    str(locked["id"]),
                    document=receipt,
                    expected_revision=None,
                    expected_composition_digest=composition["composition_digest"],
                    conn=active_conn,
                )
            await active_conn.commit()
            return None
        except BaseException:
            await active_conn.rollback()
            raise

    try:
        if conn is None:
            async with pool.connection() as owned:
                terminal = await t1(owned)
        else:
            terminal = await t1(conn)
        if terminal is not None:
            return terminal
        return await _fulfill_fixed_order(str(order["id"]), str(order["user_id"]))
    except SpecialOfferCheckoutValidationError:
        raise
    except (ValueError, KeyError, TypeError) as exc:
        raise SpecialOfferCheckoutValidationError(
            "Paketets betalnings- eller leveransbevis är ogiltiga"
        ) from exc
    except Exception as exc:
        raise SpecialOfferFulfillmentError(
            "Paketköpet kunde inte färdigbehandlas ännu."
        ) from exc


# Match the existing bounded SERIALIZABLE retry used by acquisition freeze.
# Keep the subject session lock and retry only a fully rolled-back transaction.
_FULFILLMENT_SERIALIZATION_ATTEMPTS = 3


async def _fulfill_fixed_order(order_id: str, user_id: str):
    from . import special_offer_acquisition_checkout_service as acquisition

    async with membership_support_repo.membership_subject_session(user_id) as conn:
        for attempt in range(_FULFILLMENT_SERIALIZATION_ATTEMPTS):
            try:
                await conn.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
                await course_enrollments.prepare_order_enrollment_mutation(
                    conn=conn, user_id=user_id, order_id=order_id,
                    order_type="special_offer",
                )
                await membership_support_repo.lock_membership_subject(user_id, conn=conn)
                # This caller-owned fact read preserves subject -> attempts -> orders.
                facts = await membership_support_repo.read_special_offer_buyer_facts(
                    user_id, conn=conn
                )
                order = await orders_repo.get_fixed_special_offer_order_for_update(
                    order_id, conn=conn
                )
                if order is None:
                    raise SpecialOfferCheckoutValidationError("Ordern saknas")
                composition = _fixed_composition(order)
                if str(order["user_id"]) != user_id:
                    raise SpecialOfferCheckoutValidationError("Orderns köpare har ändrats")
                receipt = _metadata(order).get("special_offer_fulfillment")
                orders_repo.validate_special_offer_fulfillment(receipt, order=order)
                if order["status"] == "refunded":
                    await conn.commit()
                    return {
                        "status": "refunded",
                        "order_id": order_id,
                        "created_count": 0,
                        "existing_count": 0,
                    }
                if order["status"] != "paid":
                    raise SpecialOfferCheckoutValidationError(
                        "Ordern saknar verifierad betalning"
                    )
                payment = await payments_repo.get_exact_special_offer_payment(
                    order_id=order_id,
                    reference=receipt["payment_reference"],
                    amount_cents=order["amount_cents"],
                    currency=order["currency"],
                    environment=_metadata(order)["stripe_mode"],
                    buyer_user_id=user_id,
                    conn=conn,
                )
                if payment is None or str(payment["id"]) != receipt["payment_id"]:
                    raise SpecialOfferCheckoutValidationError(
                        "Leveransens betalning saknas"
                    )
                await _validate_fixed_settlement(order, payment["raw_payload"], conn=conn)
                if receipt["status"] in {"blocked", "fulfilled"}:
                    await conn.commit()
                    result = {
                        "status": receipt["status"],
                        "order_id": order_id,
                        "created_count": 0,
                        "existing_count": 0,
                    }
                else:
                    now = datetime.now(timezone.utc)
                    identity = facts.get("identity") or {}
                    valid_identity = (
                        str(identity.get("user_id")) == user_id
                        and str(identity.get("auth_user_id")) == user_id
                        and identity.get("deletion_state") == "active"
                        and identity.get("deletion_review_required") is not True
                        and not any(
                            identity.get(k)
                            for k in (
                                "tombstoned_at",
                                "anonymized_at",
                                "deletion_requested_at",
                            )
                        )
                    )
                    reason = None if valid_identity else "identity_unresolved"
                    if reason is None and composition["membership_grant"]:
                        classify = (acquisition.classify_special_offer_buyer_for_fulfillment
                                    if composition["format_version"] == 2
                                    else acquisition.classify_legacy_special_offer_buyer)
                        current_class, _ = classify(
                            facts,
                            user_id=user_id,
                            now=now,
                            provider_environment=_metadata(order)["stripe_mode"],
                        )
                        allowed = (
                            {"FREE_NYFIKEN", "NEW_MEMBER"}
                            if composition["format_version"] == 2 else {"FREE_NYFIKEN"}
                        )
                        if current_class not in allowed:
                            reason = "membership_authority_conflict"
                    next_receipt = {**receipt, "revision": receipt["revision"] + 1}
                    created_count = existing_count = 0
                    if reason:
                        sources = await membership_support_repo.read_special_offer_conflict_sources(
                            user_id, membership=facts.get("membership"), conn=conn,
                        )
                        conflict = _build_fixed_conflict_provenance(
                            facts=facts, sources=sources, order=order, now=now,
                        )
                        next_receipt.update(
                            status="blocked",
                            blocked_at=now.isoformat(),
                            reason_code=reason,
                            conflict_provenance=conflict,
                        )
                    else:
                        if composition["membership_grant"]:
                            end = now + timedelta(days=30)
                            member = await memberships_repo.upsert_membership_record(
                                user_id,
                                status="active",
                                source="purchase",
                                effective_at=now,
                                expires_at=end,
                                canceled_at=None,
                                ended_at=None,
                                provider="stripe",
                                provider_customer_id=order["stripe_customer_id"],
                                provider_subscription_id=None,
                                conn=conn,
                            )
                            next_receipt.update(
                                membership_delivered=True,
                                membership_id=str(member["membership_id"]),
                                membership_start=now.isoformat(),
                                membership_end=end.isoformat(),
                            )
                            await welcome_email_service.queue_welcome_email(
                                user_id=user_id,
                                variant="member",
                                order_id=order_id,
                                conn=conn,
                            )
                        courses = await _fulfill_special_offer_order(order=order, conn=conn)
                        created_count, existing_count = (
                            int(courses["created_count"]),
                            int(courses["existing_count"]),
                        )
                        next_receipt.update(
                            status="fulfilled",
                            courses_complete=True,
                            fulfilled_at=now.isoformat(),
                        )
                    await orders_repo.write_special_offer_fulfillment(
                        order_id,
                        document=next_receipt,
                        expected_revision=receipt["revision"],
                        expected_composition_digest=composition["composition_digest"],
                        conn=conn,
                    )
                    await conn.commit()
                    result = {
                        "status": next_receipt["status"],
                        "order_id": order_id,
                        "created_count": created_count,
                        "existing_count": existing_count,
                    }
            except SerializationFailure:
                await conn.rollback()
                if attempt + 1 == _FULFILLMENT_SERIALIZATION_ATTEMPTS:
                    raise
                logger.info(
                    "special_offer_fulfillment_serialization_retry attempt=%s",
                    attempt + 1,
                )
            except BaseException:
                await conn.rollback()
                raise
            else:
                break
    if result["status"] == "fulfilled":
        await sync_onboarding_state(user_id)
        if composition["membership_grant"]:
            await acquisition_intent_service.mark_membership_active_by_order(
                order_id=order_id, user_id=user_id
            )
    return result


def _conflict_scalar(value):
    if isinstance(value, (datetime, UUID)):
        return value.isoformat() if isinstance(value, datetime) else str(value)
    if value is None or type(value) in (str, int, bool):
        return value
    raise ValueError("Unsupported conflict evidence type")


def _conflict_projection(row, fields):
    return {key: _conflict_scalar(row.get(key)) for key in fields}


def _build_fixed_conflict_provenance(*, facts, sources, order, now):
    """Freeze all observed conflicts; this function never decides resolution."""
    from . import special_offer_acquisition_checkout_service as acquisition

    user_id = str(order["user_id"])
    identity, member, election = (
        facts.get(k) or {} for k in ("identity", "membership", "election")
    )
    decision_time = acquisition._decision_time
    start, end = (
        decision_time(member.get("effective_at")),
        decision_time(member.get("expires_at")),
    )
    member_id = str(member["membership_id"]) if member.get("membership_id") else None
    identity_facts = _conflict_projection(
        identity,
        (
            "auth_user_id",
            "deletion_state",
            "deletion_review_required",
            "deletion_requested_at",
            "tombstoned_at",
            "anonymized_at",
            "updated_at",
        ),
    )
    member_facts = _conflict_projection(
        member,
        (
            "membership_id",
            "source",
            "status",
            "effective_at",
            "expires_at",
            "canceled_at",
            "ended_at",
            "provider",
            "provider_customer_id",
            "provider_subscription_id",
            "updated_at",
        ),
    )
    member_facts["subject_user_id"] = identity_facts["subject_user_id"] = user_id
    identity_facts["identity_user_id"] = _conflict_scalar(identity.get("user_id"))
    member_facts["membership_user_id"] = _conflict_scalar(member.get("user_id"))
    member_facts.update(
        elected_tier=election.get("elected_tier"),
        elected_at=_conflict_scalar(election.get("elected_at")),
        election_user_id=_conflict_scalar(election.get("user_id")),
    )
    commercial = []
    for candidate in facts.get("orders", []):
        if candidate.get("order_type") != "subscription" and not (
            member.get("provider_subscription_id")
            and candidate.get("stripe_subscription_id")
            == member["provider_subscription_id"]
        ):
            continue
        row = {
            "order_id": str(candidate["id"]),
            **_conflict_projection(
                candidate,
                (
                    "user_id",
                    "order_type",
                    "status",
                    "stripe_customer_id",
                    "stripe_subscription_id",
                    "stripe_checkout_id",
                    "stripe_payment_intent",
                    "provider",
                    "provider_customer_id",
                    "provider_subscription_id",
                    "provider_payment_reference",
                    "provider_environment",
                    "amount_cents",
                    "currency",
                    "updated_at",
                ),
            ),
        }
        row["payments"] = []
        for payment in candidate.get("payments", []):
            payload = payment.get("raw_payload")
            pay = {
                "payment_id": str(payment["id"]),
                **_conflict_projection(
                    payment,
                    (
                        "order_id",
                        "provider",
                        "provider_reference",
                        "provider_environment",
                        "status",
                        "amount_cents",
                        "currency",
                    ),
                ),
            }
            if isinstance(payload, dict):
                # Keep only scalar comparison facts, never arbitrary Stripe payloads.
                for key in (
                    "id",
                    "object",
                    "customer",
                    "subscription",
                    "period_start",
                    "period_end",
                    "paid",
                    "status",
                ):
                    value = payload.get(key)
                    if value is None or type(value) in (str, int, bool):
                        pay["invoice_" + key] = value
            row["payments"].append(pay)
        row["payments"].sort(key=lambda p: p["payment_id"])
        commercial.append(row)
    commercial.sort(key=lambda o: o["order_id"])
    member_facts["commercial_orders"] = commercial
    member_facts["customer_bindings"] = sorted(
        [
            _conflict_projection(c, ("user_id", "customer_id"))
            for c in facts.get("customers", [])
        ],
        key=lambda c: (c["user_id"] or "", c["customer_id"] or ""),
    )
    current_class, paid_provenance = acquisition.classify_special_offer_buyer(
        facts,
        user_id=user_id,
        now=now,
        provider_environment=_metadata(order)["stripe_mode"],
    )
    member_facts["paid_rights"] = (
        [paid_provenance] if current_class.startswith("CURRENT_PAID") else []
    )
    member_facts["grant_references"] = sources.get("grants", [])
    member_facts["missing_source_binding"] = (
        not bool(sources.get("grants"))
        if member.get("source") in orders_repo.SPECIAL_OFFER_GRANT_CONFLICT_CLASSES
        else False
    )
    conflicts = {}

    def add(code, source_id=None, evidence=None):
        tier, owner, entity = orders_repo.SPECIAL_OFFER_CONFLICT_CLASSES.get(
            code,
            (
                "TIER_5_UNRECOVERABLE_WITH_CURRENT_EVIDENCE",
                "Special Offer fail-closed boundary",
                "unresolved_source",
            ),
        )
        key = (code, str(source_id) if source_id is not None else "")
        selected = dict(evidence if evidence is not None else member_facts)
        if not code.startswith("S"):
            selected.pop("grant_references", None)
            selected.pop("missing_source_binding", None)
        if code not in {"C01", "C02"}:
            selected.pop("paid_rights", None)
        if code not in {"M07", "M08", "M09"}:
            for name in ("elected_tier", "elected_at", "election_user_id"):
                selected.pop(name, None)
        if code in {"M02", "M04"} and member.get("source") == "purchase":
            selected["commercial_orders"] = [
                o for o in commercial
                if member.get("provider_subscription_id")
                and o["stripe_subscription_id"] == member["provider_subscription_id"]
            ]
        elif code.startswith("C") or code.startswith("P"):
            if code in {"C01", "C02"}:
                wanted = {p["order_id"] for p in selected["paid_rights"]}
                selected["commercial_orders"] = [
                    o for o in commercial if o["order_id"] in wanted
                ]
            elif code in {"C03", "C04", "P03"}:
                selected["commercial_orders"] = [
                    o for o in commercial if o["order_id"] == str(source_id)
                ]
        else:
            selected.pop("commercial_orders", None)
            selected.pop("customer_bindings", None)
        conflicts[key] = {
            "conflict_class": code,
            "resolution_tier": tier,
            "authority_owner": owner,
            "source_entity_type": entity,
            "source_entity_id": str(source_id) if source_id is not None else None,
            "facts": selected,
        }

    if (
        str(identity.get("user_id")) != user_id
        or str(identity.get("auth_user_id")) != user_id
    ):
        add("I01", user_id, identity_facts)
    for code, state, field in (
        ("I02", "deletion_requested", "deletion_requested_at"),
        ("I03", "tombstoned", "tombstoned_at"),
        ("I04", "anonymized", "anonymized_at"),
    ):
        if identity.get("deletion_state") == state or identity.get(field) is not None:
            add(code, user_id, identity_facts)
    if identity.get("deletion_review_required") is True:
        add("I05", user_id, identity_facts)
    # Paid compositions still have identity admission, but no new membership policy.
    if (order.get("metadata") or {})["special_offer_composition"]["membership_grant"]:
        if not member_id:
            add("M01", None)
        else:
            if str(member.get("user_id")) != user_id:
                add("P02", member_id)
            if start is not None and start > now:
                add("M02", member_id)
            if member.get("status") == "inactive":
                add("M03", member_id)
            if member.get("status") == "expired" or end is not None and end <= now:
                add("M04", member_id)
            if member.get("status") == "past_due":
                add("M05", member_id)
            canceled = decision_time(member.get("canceled_at"))
            if (
                start is None
                or member.get("expires_at") is not None
                and end is None
                or start is not None
                and end is not None
                and end <= start
                or member.get("ended_at") is not None
                or member.get("canceled_at") is not None
                and (canceled is None or canceled > now)
            ):
                add("M06", member_id)
            if member.get("source") == "free":
                elected = decision_time(election.get("elected_at"))
                if (
                    not election
                    or str(election.get("user_id")) != user_id
                    or elected is None
                ):
                    add("M07", user_id)
                elif election.get("elected_tier") != "free" or elected > now:
                    add("M08", user_id)
                if member.get("canceled_at") is not None:
                    add("M09", member_id)
            for (
                source,
                code,
            ) in orders_repo.SPECIAL_OFFER_GRANT_CONFLICT_CLASSES.items():
                if member.get("source") == source:
                    add(code, member_id)
            if current_class.startswith("CURRENT_PAID"):
                add(
                    "C02"
                    if current_class == "CURRENT_PAID_CANCELLED_THROUGH_FUTURE_DATE"
                    else "C01",
                    member_id,
                )
            if member.get("source") == "purchase":
                customer, subscription = (
                    member.get("provider_customer_id"),
                    member.get("provider_subscription_id"),
                )
                if (
                    member.get("provider") != "stripe"
                    or end is None
                    or not customer
                    or not subscription
                ):
                    add("P01", member_id)
                else:
                    correlation_conflict = False
                    for binding in facts.get("customers", []):
                        if (
                            str(binding.get("user_id")) != user_id
                            or binding.get("customer_id") != customer
                        ):
                            add("P02", member_id)
                            correlation_conflict = True
                    for candidate in facts.get("orders", []):
                        correlated = (
                            candidate.get("stripe_subscription_id") == subscription
                        )
                        if (
                            correlated
                            or candidate.get("stripe_customer_id") == customer
                        ) and str(candidate.get("user_id")) != user_id:
                            add("P02", member_id)
                            correlation_conflict = True
                        if not correlated:
                            continue
                        aliases = {
                            "provider": "stripe",
                            "provider_customer_id": customer,
                            "provider_subscription_id": subscription,
                            "provider_payment_reference": candidate.get(
                                "stripe_payment_intent"
                            ),
                        }
                        if (
                            candidate.get("order_type") != "subscription"
                            or candidate.get("status") != "paid"
                            or candidate.get("stripe_customer_id") != customer
                            or any(
                                candidate.get(k) is not None and candidate[k] != v
                                for k, v in aliases.items()
                            )
                        ):
                            add("P03", str(candidate["id"]))
                            correlation_conflict = True
                        for payment in candidate.get("payments", []):
                            if payment.get("status") == "paid" and (
                                payment.get("provider") != "stripe"
                                or payment.get("provider_environment")
                                != _metadata(order)["stripe_mode"]
                                or str(payment.get("order_id")) != str(candidate["id"])
                                or type(payment.get("amount_cents")) is not int
                                or payment["amount_cents"] <= 0
                            ):
                                add("P04", str(payment["id"]))
                                correlation_conflict = True
                    if (
                        not current_class.startswith("CURRENT_PAID")
                        and not correlation_conflict
                        and start
                        and start <= now
                        and end > now
                        and member.get("status") in {"active", "canceled"}
                        and member.get("ended_at") is None
                        and identity.get("deletion_state") == "active"
                        and str(identity.get("auth_user_id")) == user_id
                    ):
                        add("P05", member_id)
        for candidate in commercial:
            if (
                candidate["order_type"] == "subscription"
                and candidate["status"] == "pending"
            ):
                evidence = dict(member_facts)
                evidence["attempts"] = [
                    a
                    for a in sources.get("attempts", [])
                    if a["order_id"] == candidate["order_id"]
                ]
                add("C03", candidate["order_id"], evidence)
            if (
                member.get("source") == "free"
                and candidate["order_type"] == "subscription"
                and candidate["status"] == "paid"
                and any(
                    p["status"] == "paid"
                    and type(p.get("invoice_period_end")) is int
                    and p["invoice_period_end"] > now.timestamp()
                    for p in candidate["payments"]
                )
            ):
                add("C04", candidate["order_id"])
    if not conflicts:
        add(
            "UNKNOWN_UNSUPPORTED",
            member_id,
            identity_facts
            if identity.get("deletion_state") != "active"
            else member_facts,
        )
    ordered = [conflicts[key] for key in sorted(conflicts)]
    primary = {k: v for k, v in ordered[0].items() if k != "facts"}
    document = {
        **primary,
        "format_version": 1,
        "resolver_generation": orders_repo.SPECIAL_OFFER_CONFLICT_GENERATION,
        "observed_at": now.isoformat(),
        "order_id": str(order["id"]),
        "buyer_user_id": user_id,
        "composition_digest": _metadata(order)["special_offer_composition"][
            "composition_digest"
        ],
        "membership_id": member_id,
        "conflicts": ordered,
        "recheckable": False,
    }
    document["provenance_digest"] = orders_repo.special_offer_provenance_digest(
        document
    )
    orders_repo.validate_special_offer_conflict_provenance(document, order=order)
    return document
