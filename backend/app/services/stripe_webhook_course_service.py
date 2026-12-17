from __future__ import annotations

import logging
from typing import Any, Mapping
from uuid import uuid4

from psycopg.types.json import Jsonb

from ..repositories import courses as courses_repo
from . import welcome_email_service

logger = logging.getLogger(__name__)


def _course_purchase_principals(
    order: Mapping[str, Any],
    *,
    event_type: str,
) -> tuple[str, str]:
    order_metadata = order.get("metadata")
    if not isinstance(order_metadata, Mapping):
        order_metadata = {}

    user_id = order.get("user_id") or order_metadata.get("user_id")
    course_id = order.get("course_id")
    if not user_id:
        logger.warning(
            "Course checkout completion missing user; order_id=%s event=%s",
            order.get("id"),
            event_type,
        )
        raise RuntimeError("Missing required webhook data: user_id")
    if not course_id:
        logger.warning(
            "Course checkout completion missing course; order_id=%s event=%s",
            order.get("id"),
            event_type,
        )
        raise RuntimeError("Missing required webhook data: course_id")
    return str(user_id), str(course_id)


def _require_purchase_enrollment_source(enrollment: Mapping[str, Any]) -> dict[str, Any]:
    if str(enrollment.get("source") or "").strip().lower() != "purchase":
        raise RuntimeError("Course purchase enrollment source is not purchase")
    return dict(enrollment)


async def handle_paid_checkout_order(
    *,
    order: Mapping[str, Any],
    event_type: str,
    conn: Any | None = None,
    send_welcome: bool = True,
    review_preexisting: bool = False,
) -> dict[str, Any]:
    user_id, course_id = _course_purchase_principals(
        order,
        event_type=event_type,
    )

    candidate_id = str(uuid4()) if review_preexisting else None
    if review_preexisting:
        existing = await courses_repo.get_course_enrollment(user_id, course_id, conn=conn)
        if existing:
            return await _record_delivery_review(conn, order, existing)
    enrollment = await courses_repo.create_course_enrollment(
        user_id=user_id,
        course_id=course_id,
        source="purchase",
        # Purchases are separate from introductory enrollments and skip the origin lookup.
        enrollment_origin="explicit",
        conn=conn,
        enrollment_id=candidate_id,
    )
    if candidate_id and str(enrollment["id"]) != candidate_id:
        # A simultaneous grant won the canonical (user, course) unique key.
        return await _record_delivery_review(conn, order, enrollment)
    confirmed_enrollment = _require_purchase_enrollment_source(enrollment)
    if send_welcome:
        await welcome_email_service.queue_welcome_email(
            user_id=user_id,
            variant="course",
            order_id=str(order["id"]),
            course_ids=(course_id,),
            conn=conn,
        )
    return confirmed_enrollment


async def _record_delivery_review(conn, order, enrollment) -> dict:
    """Keep verified funds and the earlier grant; one review per locked paid order."""
    receipt = {
        "version": 1, "reason": "existing_course_enrollment", "order_id": str(order["id"]),
        "course_id": str(order["course_id"]), "enrollment_id": str(enrollment["id"]),
        "existing_source": str(enrollment["source"]), "payment_intent": order["stripe_payment_intent"],
    }
    async with conn.cursor() as cur:
        await cur.execute(
            """UPDATE app.orders SET metadata=coalesce(metadata,'{}') || %s,updated_at=now()
               WHERE id=%s AND status='paid' AND NOT (coalesce(metadata,'{}') ? 'course_delivery_review')""",
            (Jsonb({"course_delivery_review": receipt}), order["id"]),
        )
        if cur.rowcount != 1:
            raise RuntimeError("Course delivery review could not be attached to paid order")
        await cur.execute(
            """INSERT INTO app.billing_logs(user_id,related_order_id,step,info)
               VALUES(%s,%s,'course_delivery_review',%s)""",
            (order["user_id"], order["id"], Jsonb(receipt)),
        )
    return {"course_delivery_review": receipt}


async def assert_purchase_enrollment_exists(
    *,
    order: Mapping[str, Any],
    conn: Any | None = None,
    repair_missing_enrollment: bool = False,
    event_type: str = "course_checkout_reconciliation",
) -> dict[str, Any]:
    user_id, course_id = _course_purchase_principals(
        order,
        event_type=event_type,
    )

    enrollment = await courses_repo.get_course_enrollment(
        user_id,
        course_id,
        conn=conn,
    )
    if enrollment is None:
        if repair_missing_enrollment:
            return await handle_paid_checkout_order(
                order=order,
                event_type=event_type,
                conn=conn,
                send_welcome=False,
            )
        raise RuntimeError("Course purchase is missing canonical enrollment")
    return _require_purchase_enrollment_source(enrollment)


async def revoke_paid_order_access(
    *,
    order: Mapping[str, Any],
    conn: Any | None = None,
) -> list[str]:
    previous_status = str(
        order.get("previous_status") or order.get("status") or ""
    ).strip().lower()
    if previous_status not in {"paid", "refunded"}:
        return []

    order_id = str(order.get("id") or "").strip()
    if not order_id:
        raise RuntimeError("Missing required webhook data: order_id")

    user_id, course_id = _course_purchase_principals(
        order,
        event_type="refund_reversal",
    )
    revoked = await courses_repo.revoke_course_enrollment(
        user_id,
        course_id,
        excluding_order_id=order_id,
        conn=conn,
    )
    return [course_id] if revoked else []
