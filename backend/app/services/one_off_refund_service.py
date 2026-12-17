"""Reconcile Stripe refunds with their original course or bundle purchase."""

import asyncio
import logging
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool
from ..repositories import course_achievements, courses, orders, payments
from .education_package_refund_service import validate_original_charge_refunds

logger = logging.getLogger(__name__)


def _known_order_id(value):
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError):
        return None


async def _pending_orders(customer, order_id):
    if not customer and order_id is None:
        return []
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """SELECT id,user_id,course_id,bundle_id,order_type,stripe_customer_id,stripe_checkout_id,amount_cents,currency
            FROM app.orders WHERE order_type IN ('one_off','bundle')
              AND status IN ('pending','processing','requires_action')
              AND (stripe_customer_id=%s OR id=%s::uuid)""",
            (customer, order_id),
        )
        return await cur.fetchall()


async def retry_if_checkout_is_settling(payload, context):
    """Unrelated refunds are ignored; a proven early course refund must be redelivered."""
    from .education_stripe_client import EducationStripeClient, reference

    intent = reference(payload.get("payment_intent"))
    if not isinstance(intent, str) or not intent.startswith("pi_"):
        return
    customer = reference(payload.get("customer"))
    hint = _known_order_id((payload.get("metadata") or {}).get("order_id"))
    candidates = await _pending_orders(customer, hint)
    if not candidates:
        return
    client = await asyncio.to_thread(EducationStripeClient, context)
    sessions = await asyncio.to_thread(client.checkouts_for_payment_intent, intent)
    for session in sessions:
        metadata = session.get("metadata") or {}
        for order in candidates:
            order_id = str(order["id"])
            if (
                session.get("object") == "checkout.session"
                and session.get("mode") == "payment"
                and type(session.get("livemode")) is bool
                and session["livemode"] == (client.environment == "live")
                and reference(session.get("payment_intent")) == intent
                and metadata.get("checkout_type")
                == ("course" if order["order_type"] == "one_off" else "bundle")
                and str(metadata.get("order_id") or "") == order_id
                and session.get("client_reference_id") == order_id
                and (
                    str(metadata.get("user_id") or "") == str(order["user_id"])
                    if order["order_type"] == "one_off"
                    else str(metadata.get("bundle_id") or "") == str(order["bundle_id"])
                )
                and reference(session.get("customer")) == order["stripe_customer_id"]
                and order["stripe_customer_id"]
                and (not customer or customer == order["stripe_customer_id"])
                and order["stripe_checkout_id"] in (None, session.get("id"))
                and session.get("amount_total") == order["amount_cents"]
                and session.get("currency") == order["currency"]
            ):
                raise RuntimeError("Refund arrived before one-off Checkout settlement")


async def find_from_paid_payment(intent, *, conn=None):
    if not isinstance(intent, str) or not intent.startswith("pi_"):
        return None
    if conn is None:
        async with pool.connection() as owned:
            return await find_from_paid_payment(intent, conn=owned)
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """SELECT o.* FROM app.orders o WHERE o.order_type in ('one_off','bundle')
            AND o.stripe_payment_intent IS NULL AND EXISTS(SELECT 1 FROM app.payments p
            WHERE p.order_id=o.id AND p.status='paid' AND p.provider='stripe'
              AND (p.provider_reference=%s OR p.raw_payload->>'payment_intent'=%s))
            ORDER BY o.id LIMIT 2""",
            (intent, intent),
        )
        rows = await cur.fetchall()
    if len(rows) > 1:
        raise ValueError("Ambiguous historical one-off payment")
    return dict(rows[0]) if rows else None


async def record_review(order, reason, *, event_id=None, conn=None):
    if conn is None:
        async with pool.connection() as owned, owned.transaction():
            return await record_review(order, reason, event_id=event_id, conn=owned)
    changed = await conn.execute(
        """UPDATE app.orders SET metadata=COALESCE(metadata,'{}'::jsonb)
        || jsonb_build_object('one_off_refund_review',jsonb_build_object(
        'state','manual_review','reason',%s::text,'event_id',%s::text,'observed_at',now()))
        WHERE id=%s AND (metadata->'one_off_refund_review'->>'reason' IS DISTINCT FROM %s
             OR metadata->'one_off_refund_review'->>'event_id' IS DISTINCT FROM %s)""",
        (reason, event_id, order["id"], reason, event_id),
    )
    if changed.rowcount:
        logger.error(
            "One-off refund requires review: order=%s reason=%s", order["id"], reason
        )
    return {"status": "manual_review"}


async def reconcile(order, payload, snapshot, *, event_id=None, conn=None):
    if conn is None:
        async with pool.connection() as owned:
            return await reconcile(
                order, payload, snapshot, event_id=event_id, conn=owned
            )
    try:
        async with conn.transaction():
            return await _apply(conn, order, payload, snapshot, event_id)
    except ValueError as exc:
        # Retain the review in the caller's transaction after the financial
        # savepoint rolled back. No second pool connection is needed.
        return await record_review(order, str(exc), event_id=event_id, conn=conn)


async def _apply(conn, order, payload, snapshot, event_id):
    intent = order.get("stripe_payment_intent") or payload.get("payment_intent")
    if not snapshot or not isinstance(intent, str) or not intent.startswith("pi_"):
        raise ValueError("Missing original one-off payment evidence")
    async with conn.cursor(row_factory=dict_row) as cur:
        if order.get("course_id"):
            course_ids = [str(order["course_id"])]
        else:
            await cur.execute(
                "SELECT course_id FROM app.bundle_order_courses WHERE order_id=%s ORDER BY course_id",
                (order["id"],),
            )
            course_ids = [str(r["course_id"]) for r in await cur.fetchall()]
            if not course_ids:
                raise ValueError("Missing original bundle order course snapshot")
        await course_achievements.prepare_mutation(
            conn=conn, subject_ids=[str(order["user_id"])], course_ids=course_ids
        )
        await cur.execute(
            """SELECT o.* FROM app.orders o WHERE o.stripe_payment_intent=%s OR
                (o.stripe_payment_intent IS NULL AND EXISTS(SELECT 1 FROM app.payments p WHERE p.order_id=o.id
                 AND p.status='paid' AND p.provider='stripe' AND (p.provider_reference=%s OR p.raw_payload->>'payment_intent'=%s)))
                ORDER BY o.id FOR UPDATE""",
            (intent, intent, intent),
        )
        owners = await cur.fetchall()
        if len(owners) != 1 or str(owners[0]["id"]) != str(order["id"]):
            raise ValueError("Ambiguous original one-off payment")
        order = owners[0]
        if order["status"] in ("pending", "processing", "requires_action"):
            # The refund arrived before the Checkout settlement. Leave the
            # provider event unacknowledged so Stripe retries after fulfillment.
            raise RuntimeError("Refund arrived before one-off payment settlement")
        if order["status"] not in ("paid", "refunded") or order["order_type"] not in (
            "one_off",
            "bundle",
        ):
            raise ValueError("One-off payment has not settled")
        env = snapshot["environment"]
        if env not in ("test", "live") or order.get("provider_environment") not in (
            None,
            env,
        ):
            raise ValueError("Refund environment mismatch")
        await cur.execute(
            """SELECT 1 FROM app.payments WHERE order_id=%s AND status='paid' AND provider='stripe'
            AND amount_cents=%s AND lower(currency)=lower(%s)
            AND (provider_environment IS NULL OR provider_environment=%s)
            AND (provider_reference=%s OR raw_payload->>'payment_intent'=%s OR
                 (provider_reference=%s AND raw_payload->>'id'=%s))""",
            (
                order["id"],
                order["amount_cents"],
                order["currency"],
                env,
                intent,
                intent,
                order["stripe_checkout_id"],
                order["stripe_checkout_id"],
            ),
        )
        if not await cur.fetchone():
            raise ValueError("Missing matching settled one-off payment")
        if not order.get("stripe_customer_id"):
            await cur.execute(
                "SELECT customer_id FROM app.stripe_customers WHERE user_id=%s",
                (order["user_id"],),
            )
            owner = await cur.fetchone()
            if not owner:
                raise ValueError("Missing verified one-off customer")
            order = dict(order, stripe_customer_id=owner["customer_id"])
        charge = snapshot["charge"]
        if ("captured" in charge and charge["captured"] is not True) or (
            "amount_captured" in charge
            and charge["amount_captured"] != order["amount_cents"]
        ):
            raise ValueError("Original charge is not fully captured")
        refunds, _ = validate_original_charge_refunds(
            order, payload, snapshot, payment=intent, environment=env
        )
        await cur.execute(
            """SELECT 1 FROM app.payments WHERE order_id=%s AND provider='stripe' AND status='refunded'
                 AND metadata->>'terms_version' IS DISTINCT FROM 'one_off_refund_v1' LIMIT 1""",
            (order["id"],),
        )
        if await cur.fetchone():
            raise ValueError("Historical one-off refund requires reconciliation")
        for refund in refunds:
            await payments.record_verified_stripe_refund(
                conn,
                order=order,
                refund=refund,
                environment=env,
                event_id=event_id,
                terms_version="one_off_refund_v1",
                payment_intent=intent,
            )
        await cur.execute(
            """SELECT COALESCE(sum(amount_cents),0)::bigint AS total FROM app.payments
            WHERE order_id=%s AND provider='stripe' AND status='refunded' AND provider_environment=%s
                AND metadata->>'terms_version'='one_off_refund_v1' AND metadata->>'original_payment_reference'=%s""",
            (order["id"], env, intent),
        )
        total = (await cur.fetchone())["total"]
        if total > order["amount_cents"]:
            raise ValueError("Refund ledger exceeds original payment")
        existing = (order.get("metadata") or {}).get("one_off_refund")
        if existing:
            if (
                order["status"] != "refunded"
                or existing["original_payment_reference"] != intent
                or total != order["amount_cents"]
            ):
                raise ValueError("Invalid one-off refund receipt")
            return existing
        if order["status"] == "refunded":
            raise ValueError("Historical refunded order has no verified receipt")
        result = {
            "schema_version": "one_off_refund_v1",
            "original_payment_reference": intent,
            "refunded_amount_cents": total,
            "revoked_course_ids": [],
            "retained_course_ids": list(course_ids),
        }
        if total < order["amount_cents"]:
            return result
        await orders.mark_order_refunded(order["id"], payment_intent=intent, conn=conn)
        review = (order.get("metadata") or {}).get("course_delivery_review")
        if review is not None and (
            not isinstance(review, dict)
            or review.get("version") != 1
            or review.get("order_id") != str(order["id"])
            or review.get("payment_intent") != intent
        ):
            raise ValueError("Unverifiable original course delivery")
        # An overlapping purchase remained an economic charge, but this order
        # never created the earlier enrollment. It cannot revoke that grant.
        for course_id in [] if review is not None else course_ids:
            if await courses.revoke_course_enrollment(
                str(order["user_id"]),
                course_id,
                excluding_order_id=str(order["id"]),
                conn=conn,
            ):
                result["revoked_course_ids"].append(course_id)
                result["retained_course_ids"].remove(course_id)
        await cur.execute(
            "UPDATE app.orders SET metadata=metadata || %s WHERE id=%s",
            (Jsonb({"one_off_refund": result}), order["id"]),
        )
        return result
