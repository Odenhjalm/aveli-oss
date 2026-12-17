
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID

from pydantic import BaseModel

from ..db import get_conn


class PurchaseReceipt(BaseModel):
    order_id: UUID
    status: Literal["pending", "fulfilled", "refunded", "failed", "canceled", "review"]
    amount_cents: int
    currency: str
    course_slug: str | None


def return_url(url: str, order_id: str) -> str:
    """Put the server's order reference inside the actual app route (path or hash)."""
    parsed = urlsplit(url)
    route_in_fragment = parsed.fragment.startswith("/")
    route = urlsplit(parsed.fragment) if route_in_fragment else parsed
    pairs = [
        (k, v)
        for k, v in parse_qsl(route.query, keep_blank_values=True)
        if k != "purchase_order_id"
    ]
    pairs.append(("purchase_order_id", str(order_id)))
    # Stripe expands the literal placeholder when Checkout redirects.
    route = route._replace(query=urlencode(pairs, safe="{}"))
    return (
        urlunsplit(parsed._replace(fragment=urlunsplit(route)))
        if route_in_fragment
        else urlunsplit(route)
    )


async def read_receipt(
    *, user_id: str, order_id: UUID | None, session_id: str | None
) -> PurchaseReceipt | None:
    if order_id is None and not session_id:
        return None
    async with get_conn() as cur:
        await cur.execute(
            """
            SELECT o.id AS order_id, o.status AS order_status, o.amount_cents, o.currency, c.slug AS course_slug,
                   (SELECT count(*) FROM app.payments p
                     WHERE p.order_id = o.id AND p.status = 'paid' AND p.provider = 'stripe'
                       AND p.currency = o.currency AND p.amount_cents = o.amount_cents
                       AND (p.provider_environment IS NULL OR p.provider_environment = env.mode)
                       AND (p.raw_payload->>'livemode' IS NULL OR env.mode IS NULL OR
                            p.raw_payload->>'livemode' = CASE env.mode WHEN 'test' THEN 'false' WHEN 'live' THEN 'true' END)
                       AND (p.provider_reference = o.stripe_payment_intent
                            OR p.raw_payload->>'payment_intent' = o.stripe_payment_intent
                            OR (p.provider_reference = o.stripe_checkout_id
                                AND p.raw_payload->>'id' = o.stripe_checkout_id))) AS paid_rows,
                   NOT EXISTS (SELECT 1 FROM app.orders other WHERE other.id <> o.id
                               AND other.stripe_payment_intent = o.stripe_payment_intent) AS unique_intent,
                   delivery.target_count, delivery.access_ready, o.metadata ? 'course_delivery_review' AS delivery_review,
                   o.metadata->'checkout_session_failed'->>'session_id' = o.stripe_checkout_id AS async_failed
              FROM app.orders o LEFT JOIN app.courses c ON c.id=o.course_id
              CROSS JOIN LATERAL (SELECT coalesce(o.provider_environment, o.metadata->>'stripe_mode',
                    CASE WHEN starts_with(o.stripe_checkout_id, 'cs_test_') THEN 'test'
                         WHEN starts_with(o.stripe_checkout_id, 'cs_live_') THEN 'live' END) AS mode) env
              CROSS JOIN LATERAL (
                  SELECT count(*) AS target_count, bool_and(e.id IS NOT NULL) AS access_ready
                    FROM (SELECT o.course_id AS id WHERE o.course_id IS NOT NULL
                          UNION ALL SELECT b.course_id FROM app.bundle_order_courses b
                           WHERE b.order_id=o.id AND b.bundle_id=o.bundle_id) targets
                    LEFT JOIN app.course_enrollments e ON e.user_id=o.user_id
                        AND e.course_id=targets.id AND e.source='purchase'
              ) delivery
             WHERE o.user_id=%s AND o.order_type IN ('one_off','bundle')
               AND (%s::uuid IS NULL OR o.id=%s::uuid)
               AND (%s::text IS NULL OR o.stripe_checkout_id=%s)
               AND NOT EXISTS (SELECT 1 FROM app.orders other WHERE other.id <> o.id
                               AND other.stripe_checkout_id = o.stripe_checkout_id)
            """,
            (user_id, order_id, order_id, session_id, session_id),
        )
        rows = await cur.fetchmany(2)
    if len(rows) != 1:
        return None
    row = rows[0]
    status = str(row["order_status"])
    if status == "paid" and (
        row["delivery_review"]
        or row["target_count"] == 0
        or row["paid_rows"] != 1
        or not row["unique_intent"]
    ):
        status = "review"
    elif status == "paid" and row["access_ready"]:
        status = "fulfilled"
    elif status == "pending" and row["async_failed"]:
        status = "failed"
    elif status not in {"refunded", "failed", "canceled"}:
        status = "pending"
    return PurchaseReceipt(
        order_id=row["order_id"],
        status=status,
        amount_cents=row["amount_cents"],
        currency=row["currency"],
        course_slug=row["course_slug"],
    )
