"""Admission to a second payable surface for the same buyer and course."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from psycopg.rows import dict_row

from . import courses


class CoursePurchaseConflict(Exception):
    def __init__(self, code: str, *, order_id: str | None = None):
        super().__init__(code)
        self.code = code
        self.order_id = order_id


async def lock_course_rights(
    conn: Any, user_id: object, course_ids: Sequence[object]
) -> None:
    # The price is deliberately absent. Single courses and package reservations
    # take the same locks in course-ID order, before reading overlapping orders.
    for course_id in sorted({str(value) for value in course_ids}):
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (f"app.orders.checkout.course-right:{user_id}:{course_id}",),
        )


async def has_unresolved_single_course(
    conn: Any, user_id: object, course_ids: Sequence[object]
) -> bool:
    row = await (
        await conn.execute(
            """SELECT EXISTS(SELECT 1 FROM app.orders
            WHERE user_id=%s AND order_type='one_off' AND course_id=ANY(%s::uuid[])
              AND (status IN ('pending','requires_action','processing')
                   OR (status='paid' AND NOT EXISTS (
                       SELECT 1 FROM app.course_enrollments ce
                       WHERE ce.user_id=orders.user_id AND ce.course_id=orders.course_id)))) AS pending""",
            (user_id, list(course_ids)),
        )
    ).fetchone()
    return bool(row["pending"] if isinstance(row, Mapping) else row[0])


def full_refund_proven(order: Mapping[str, Any]) -> bool:
    metadata = order.get("metadata") or {}
    for field, version in (
        ("one_off_refund", "one_off_refund_v1"),
        ("education_refund", "education_refund_v1"),
    ):
        receipt = metadata.get(field)
        if not isinstance(receipt, Mapping):
            continue
        reference = receipt.get("original_payment_reference")
        if (
            receipt.get("schema_version") == version
            and bool(reference)
            and reference
            in (
                order.get("stripe_payment_intent"),
                order.get("provider_payment_reference"),
            )
            and receipt.get("refunded_amount_cents") == order["amount_cents"]
        ):
            return True
    return bool(order["legacy_full_charge_refund"])


async def require_no_course_access(
    user_id: object, course_id: object, *, conn=None
) -> None:
    if await courses.get_course_entry_enrollment(
        str(user_id), str(course_id), conn=conn
    ):
        raise CoursePurchaseConflict("already_owned")
    if await courses.get_course_enrollment(str(user_id), str(course_id), conn=conn):
        raise CoursePurchaseConflict("access_review")


async def read_pending_course_order(
    conn: Any, *, user_id: object, course_id: object
) -> dict | None:
    """Read rights and legacy economic evidence inside the caller's reservation."""
    await lock_course_rights(conn, user_id, [course_id])
    # Immutable order snapshots also cover purchases made in a package. A v3
    # snapshot includes previously owned courses, but only remaining courses
    # were bought in that transaction.
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            SELECT o.*, o.created_at < clock_timestamp() - interval '23 hours' AS past_replay_window,
              EXISTS(SELECT 1 FROM app.payments p
                WHERE p.order_id=o.id AND p.status='paid') AS has_paid_payment,
              EXISTS(SELECT 1 FROM app.payments p WHERE o.status='paid'
                AND p.order_id=o.id AND p.provider='stripe' AND p.status='paid'
                AND p.amount_cents=o.amount_cents AND p.currency=o.currency
                AND o.stripe_payment_intent IS NOT NULL
                AND (p.provider_reference=o.stripe_payment_intent OR
                    (p.provider_reference=o.stripe_checkout_id AND p.raw_payload->>'payment_intent'=o.stripe_payment_intent))
              ) AS verified_paid_course,
              EXISTS(SELECT 1 FROM app.payments p WHERE o.status='refunded'
                AND p.order_id=o.id AND p.provider='stripe' AND p.status='refunded'
                AND p.metadata->>'event'='charge.refunded'
                AND p.raw_payload @> jsonb_build_object(
                    'object','charge','refunded',true,'amount',o.amount_cents,
                    'amount_refunded',o.amount_cents,'currency',o.currency)
                AND p.provider_reference=o.stripe_payment_intent
                AND p.raw_payload->>'payment_intent'=o.stripe_payment_intent
              ) AS legacy_full_charge_refund
            FROM app.orders o
            WHERE o.user_id=%s AND (
                (o.order_type='one_off' AND o.course_id=%s)
                OR EXISTS(SELECT 1 FROM app.bundle_order_courses b
                          WHERE b.order_id=o.id AND b.course_id=%s)
                OR EXISTS(SELECT 1 FROM app.special_offer_order_courses s
                          LEFT JOIN app.education_package_order_terms t ON t.order_id=s.order_id
                          WHERE s.order_id=o.id AND s.course_id=%s
                            AND (t.order_id IS NULL OR t.frozen_terms->'remaining_course_ids' ? s.course_id::text)))
            ORDER BY o.id FOR UPDATE OF o""",
            (user_id, course_id, course_id, course_id),
        )
        rows = await cur.fetchall()

    await require_no_course_access(user_id, course_id, conn=conn)

    pending = []
    blocked = []
    for row in rows:
        status = row["status"]
        if status == "refunded":
            if not full_refund_proven(row):
                raise CoursePurchaseConflict("access_review")
        elif status in ("failed", "canceled"):
            if row["has_paid_payment"]:
                raise CoursePurchaseConflict("access_review")
        elif (
            status == "pending"
            and row["order_type"] == "one_off"
            and not row["has_paid_payment"]
        ):
            if row["past_replay_window"] and not (
                row.get("stripe_checkout_id")
                or (row.get("metadata") or {}).get("stripe_checkout_id")
            ):
                # A creation response may have been lost. Stripe may already have
                # pruned the idempotency key, so reposting can charge a second time.
                raise CoursePurchaseConflict("access_review")
            pending.append(row)
        else:
            blocked.append(row)
    if blocked:
        original = blocked[0]
        order_id = None
        if (
            len(blocked) == 1
            and not pending
            and original["order_type"] == "one_off"
            and original["verified_paid_course"]
        ):
            order_id = str(original["id"])
        raise CoursePurchaseConflict("payment_processing", order_id=order_id)
    if len(pending) > 1:
        raise CoursePurchaseConflict("access_review")
    return pending[0] if pending else None


class PendingSingleCourse(Exception):
    def __init__(self, user_id, course_ids):
        super().__init__("A separate course order is not yet resolved")
        self.user_id = str(user_id)
        self.course_ids = [str(course_id) for course_id in course_ids]


async def unresolved_courses(user_id: str, course_ids: Sequence[str]) -> list[dict]:
    from ..db import pool

    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """SELECT id,course_id,amount_cents,currency,stripe_customer_id,
                       COALESCE(stripe_checkout_id,metadata->>'stripe_checkout_id') AS session_id
                FROM app.orders WHERE user_id=%s AND course_id=ANY(%s::uuid[])
                  AND order_type='one_off' AND status='pending'
                  AND COALESCE(stripe_checkout_id,metadata->>'stripe_checkout_id') IS NOT NULL
                ORDER BY created_at,id LIMIT 10""",
                (user_id, list(course_ids)),
            )
            return await cur.fetchall()
