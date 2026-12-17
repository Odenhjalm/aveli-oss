from __future__ import annotations

import logging


from ..db import pool
from ..repositories import orders as orders_repo
from ..repositories import payments as payments_repo
from ..services import checkout_service, stripe_webhook_course_service, subscription_service

logger = logging.getLogger(__name__)


async def handle_payment_intent_succeeded(payload: dict[str, object]) -> None:
    disposition = await subscription_service.observe_ordinary_checkout_financial_event(
        "payment_intent.succeeded", payload,
    )
    if disposition is not subscription_service.FinancialEventDisposition.NOT_APPLICABLE:
        return
    await checkout_service.handle_payment_intent_succeeded(payload)


async def handle_refund_event(
    event_type: str,
    payload: dict[str, object],
    *,
    conn: object | None = None,
    refund_snapshot: dict | None = None,
) -> None:
    payment_intent_id: str | None = None
    if event_type == "payment_intent.canceled":
        intent_value = payload.get("id")
        if isinstance(intent_value, str):
            payment_intent_id = intent_value
    elif event_type == "charge.refunded":
        intent_value = payload.get("payment_intent")
        if isinstance(intent_value, str):
            payment_intent_id = intent_value

    if not payment_intent_id:
        logger.info("Refund event missing payment intent id: event=%s", event_type)
        return

    disposition = await subscription_service.observe_ordinary_checkout_financial_event(
        event_type,
        payload,
    )
    if (
        disposition
        is subscription_service.FinancialEventDisposition.CORRELATION_UNPROVEN
    ):
        return

    if event_type == "payment_intent.canceled":
        # Cancellation cannot establish that money was returned.
        return

    async def _execute(active_conn: object) -> None:
        order = await orders_repo.get_order_by_payment_intent(
            payment_intent_id,
            conn=active_conn,
        )
        if not order:
            from .one_off_refund_service import find_from_paid_payment

            order = await find_from_paid_payment(payment_intent_id, conn=active_conn)
        if not order:
            logger.info(
                "Refund event could not match order by payment intent: %s",
                payment_intent_id,
            )
            return

        if order.get("order_type") == "own_session":
            from .company_session_rights import verified_refunds
            async with active_conn.transaction():
                await verified_refunds(active_conn,order,payload,refund_snapshot,payments_repo.current_provider_event_id())
            return

        if order.get("order_type") == "gift_card":
            from .gift_card_service import apply_refund
            await apply_refund(order, payload, refund_snapshot,
                               event_id=payments_repo.current_provider_event_id(), conn=active_conn)
            return

        from . import education_package_refund_service as education_refunds

        if education_refunds.is_education(order):
            if event_type == "charge.refunded":
                await education_refunds.apply_verified_refund(
                    order_id=order["id"],
                    user_id=order["user_id"],
                    payload=payload,
                    snapshot=refund_snapshot,
                    event_id=payments_repo.current_provider_event_id(),
                    conn=active_conn,
                )
            # A canceled intent is not a successful refund or authority to
            # remove previously purchased education time.
            return

        if order.get("course_id") or order.get("order_type") in ("one_off", "bundle"):
            from .one_off_refund_service import reconcile

            await reconcile(
                order,
                payload,
                refund_snapshot,
                event_id=payments_repo.current_provider_event_id(),
                conn=active_conn,
            )
            return

        refunded_order = await orders_repo.mark_order_refunded(
            order["id"],
            payment_intent=payment_intent_id,
            conn=active_conn,
        )
        if not refunded_order:
            return

        if refunded_order.get("course_id"):
            await stripe_webhook_course_service.revoke_paid_order_access(
                order=refunded_order,
                conn=active_conn,
            )

        await payments_repo.record_payment(
            order_id=refunded_order["id"],
            provider="stripe",
            provider_reference=payment_intent_id,
            status="refunded",
            amount_cents=int(refunded_order.get("amount_cents") or 0),
            currency=(refunded_order.get("currency") or "sek").lower(),
            metadata={"event": event_type},
            payload=payload,
            conn=active_conn,
        )

    if conn is not None:
        await _execute(conn)
        return

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        try:
            await _execute(active_conn)
            await active_conn.commit()
        except Exception:
            await active_conn.rollback()
            raise
