
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Literal, Sequence

from ..config import settings
from ..utils.membership_status import is_membership_row_active
from . import email_service, notification_service
from .membership_access import membership_tier_from_row
from .notification_contracts import validate_notification_payload
from .welcome_email_renderer import render_welcome_email

logger = logging.getLogger(__name__)
WELCOME_EMAIL_NOTIFICATION_TYPE = "welcome_email"
MAX_DELIVERY_ATTEMPTS = 5


def automation_started(*, now: datetime | None = None) -> bool:
    """Hold only sends during the initial catch-up; keep recording events."""
    starts_at = settings.welcome_email_automation_starts_at
    return starts_at is None or (now or datetime.now(timezone.utc)) >= starts_at


async def queue_welcome_email(
    *,
    user_id: str,
    variant: Literal["course", "nyfiken", "member"],
    order_id: str | None = None,
    course_ids: Sequence[str] = (),
    activated_at: datetime | None = None,
    conn: Any | None = None,
) -> notification_service.NotificationCreateResult:
    payload: dict[str, Any] = {"variant": variant}
    if variant in {"course", "member"}:
        if not order_id:
            raise ValueError("order_id is required for a purchase welcome")
        payload["order_id"] = order_id
        if variant == "course":
            payload["course_ids"] = list(course_ids)
    elif activated_at is not None:
        payload["activated_at"] = activated_at.isoformat()
    payload = validate_notification_payload(
        WELCOME_EMAIL_NOTIFICATION_TYPE, payload
    ).payload
    if variant in {"course", "member"}:
        identity = payload["order_id"]
    elif "activated_at" in payload:
        identity = f"{user_id}:{payload['activated_at']}"
    else:
        # Compatibility for callers/rows from before event-based activations.
        identity = user_id
    return await notification_service.create_notification(
        user_id,
        WELCOME_EMAIL_NOTIFICATION_TYPE,
        payload,
        f"welcome_email:{variant}:{identity}",
        conn=conn,
    )


async def deliver_email_for_notification(
    cur: Any,
    delivery: dict[str, Any],
) -> tuple[str, str | None]:
    if not automation_started():
        return "deferred", "welcome_email_automation_not_started"
    try:
        payload = validate_notification_payload(
            WELCOME_EMAIL_NOTIFICATION_TYPE, delivery.get("payload_json")
        ).payload
    except (ValueError, TypeError):
        return "failed", "welcome_email_payload_invalid"

    user_id = str(delivery["user_id"])
    await cur.execute(
        """
        select s.deletion_state::text as deletion_state,
               u.email, p.display_name,
               m.source::text as membership_source,
               m.status::text as status, m.expires_at
          from app.auth_subjects s
          join auth.users u on u.id = s.user_id
          left join app.profiles p on p.user_id = s.user_id
          left join app.memberships m on m.user_id = s.user_id
         where s.user_id = %s::uuid
        """,
        (user_id,),
    )
    recipient = await cur.fetchone()
    if not recipient or recipient["deletion_state"] != "active":
        return "suppressed", "account_inactive"
    address = str(recipient.get("email") or "").strip()
    if not address:
        return "failed", "recipient_email_missing"

    variant = payload["variant"]
    course_titles: list[str] = []
    if "order_id" in payload:
        await cur.execute(
            "select status::text as status from app.orders where id=%s::uuid and user_id=%s::uuid",
            (payload["order_id"], user_id),
        )
        order = await cur.fetchone()
        if not order or order["status"] != "paid":
            return "suppressed", f"{variant}_order_not_paid"
    if variant == "course":
        await cur.execute(
            """
            select c.id::text as course_id, c.title
              from app.courses c
              join app.course_enrollments ce on ce.course_id=c.id
             where ce.user_id=%s::uuid and c.id=any(%s::uuid[])
             order by array_position(%s::uuid[], c.id)
            """,
            (user_id, payload["course_ids"], payload["course_ids"]),
        )
        courses = await cur.fetchall()
        if {str(row["course_id"]) for row in courses} != set(payload["course_ids"]):
            return "suppressed", "purchased_course_access_missing"
        course_titles = [str(row["title"]) for row in courses]
    elif "order_id" not in payload and "activated_at" not in payload:
        # Older queued rows have no immutable event identity. Preserve their
        # original eligibility check; newer events are independent of later
        # purchases, so an upgrade never suppresses an earlier free activation.
        expected_source = "free" if variant == "nyfiken" else "purchase"
        if recipient[
            "membership_source"
        ] != expected_source or not is_membership_row_active(recipient):
            return "suppressed", "welcome_membership_no_longer_current"

    rendered = render_welcome_email(
        variant=variant,
        recipient_name=recipient.get("display_name"),
        course_titles=course_titles,
        logo_url=email_service.resolve_email_logo_url(),
        has_paid_membership=membership_tier_from_row(
            {
                **recipient,
                "source": recipient["membership_source"],
            }
        )
        == "paid",
    )
    try:
        result = await email_service.send_email(
            conn=getattr(cur, "connection", None),
            to_email=address,
            subject=rendered.subject,
            text_body=rendered.text_body,
            html_body=rendered.html_body,
            required=True,
            idempotency_key=f"notification-delivery:{delivery['delivery_id']}",
        )
    except email_service.EmailRecipientOptedOut as exc:
        return "suppressed", exc.code
    except email_service.EmailServiceError as exc:
        status = (
            "failed"
            if int(delivery.get("attempts") or 0) + 1 >= MAX_DELIVERY_ATTEMPTS
            else "pending"
        )
        return status, exc.code
    if result.mode != "sent":
        return "failed", "welcome_email_not_sent"
    logger.info(
        "Welcome email sent delivery_id=%s variant=%s provider_message_id=%s",
        delivery["delivery_id"],
        variant,
        result.provider_message_id,
    )
    return "sent", None
