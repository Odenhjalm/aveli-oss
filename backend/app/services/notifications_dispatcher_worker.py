from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from typing import Any

from psycopg.rows import dict_row

from ..config import settings
from ..db import pool
from ..observability import log_buffer
from ..repositories import teacher_offer_campaign_delivery_attempts as campaign_attempt_repo
from ..repositories import notification_email_dispatches as email_dispatch_repo
from . import (
    credential_email_service,
    dpp_email_delivery_policy,
    gift_card_mail,
    company_session_rights,
    company_session_documents,
    company_session_performer_notices,
    company_session_contact,
    company_session_sms,
    assessment_teacher_notice_service,
    notification_email_dispatch_service,
    notification_service,
    intro_lesson_email_service,
    intro_offer_email_service,
    intro_start_email_service,
    live_lesson_email_service,
    push_provider,
    receipt_email_service,
    teacher_offer_campaign_email_service,
    teacher_offer_campaign_delivery_service,
    welcome_email_service,
)

logger = logging.getLogger(__name__)

_worker_task: asyncio.Task[None] | None = None
_verification_mode = False
_worker_run_started_at: float | None = None
_DEFAULT_BATCH_SIZE = 50
_MAX_ATTEMPTS = 5


async def _deliver_in_app(delivery: dict[str, Any]) -> tuple[str, str | None]:
    if delivery.get("notification_type") == "profile_window_information":
        raise ValueError("generic in_app delivery cannot create profile presentation evidence")
    del delivery
    return "sent", None


def _push_message_for_delivery(delivery: dict[str, Any]) -> push_provider.PushMessage:
    payload = delivery.get("payload_json")
    payload_dict = payload if isinstance(payload, dict) else {}
    title = "New lesson unlocked"
    body = str(payload_dict.get("title") or "").strip() or title
    data = {
        "notification_id": str(delivery["notification_id"]),
        "type": str(delivery["notification_type"]),
    }
    for key in ("course_id", "lesson_id"):
        value = payload_dict.get(key)
        if value is not None:
            data[key] = str(value)
    return push_provider.PushMessage(title=title, body=body, data=data)


async def _ensure_push_device_deliveries(
    cur: Any,
    delivery: dict[str, Any],
) -> None:
    await cur.execute(
        """
        insert into app.notification_push_device_deliveries (
            delivery_id,
            notification_id,
            device_id
        )
        select %s::uuid,
               %s::uuid,
               ud.id
          from app.user_devices as ud
         where ud.user_id = %s::uuid
           and ud.active = true
        on conflict (delivery_id, device_id) do nothing
        """,
        (
            delivery["delivery_id"],
            delivery["notification_id"],
            delivery["user_id"],
        ),
    )


async def _push_delivery_summary(cur: Any, delivery_id: str) -> tuple[int, int, int]:
    await cur.execute(
        """
        select count(*)::int as total,
               count(*) filter (where status = 'sent')::int as sent,
               count(*) filter (where status = 'failed')::int as failed
          from app.notification_push_device_deliveries
         where delivery_id = %s::uuid
        """,
        (delivery_id,),
    )
    row = await cur.fetchone()
    if row is None:
        return 0, 0, 0
    return int(row["total"] or 0), int(row["sent"] or 0), int(row["failed"] or 0)


async def _deliver_push(cur: Any, delivery: dict[str, Any]) -> tuple[str, str | None]:
    await _ensure_push_device_deliveries(cur, delivery)
    await cur.execute(
        """
        select pdd.id::text as push_delivery_id,
               ud.id::text as device_id,
               ud.push_token,
               ud.platform
          from app.notification_push_device_deliveries as pdd
          join app.user_devices as ud
            on ud.id = pdd.device_id
           and ud.active = true
          join app.auth_subjects as a
            on a.user_id = ud.user_id
           and coalesce(to_jsonb(a) ->> 'deletion_state', 'active') = 'active'
         where pdd.delivery_id = %s::uuid
           and pdd.status <> 'sent'
           and pdd.status <> 'suppressed'
           and pdd.attempts < %s
         order by ud.created_at asc, ud.id asc
         for update of pdd
        """,
        (delivery["delivery_id"], _MAX_ATTEMPTS),
    )
    device_deliveries = [dict(row) for row in await cur.fetchall()]
    if not device_deliveries:
        total, sent, failed = await _push_delivery_summary(cur, delivery["delivery_id"])
        if total == 0 or total == sent:
            return "sent", None
        return "failed", "push delivery has no remaining deliverable devices"

    message = _push_message_for_delivery(delivery)
    try:
        provider = push_provider.get_push_provider()
        provider_error: Exception | None = None
    except Exception as exc:  # configuration errors are recorded per device
        provider = None
        provider_error = exc

    failed_errors: list[str] = []
    for device_delivery in device_deliveries:
        status = "sent"
        error_text = None
        provider_message_id = None
        try:
            if provider_error is not None:
                raise provider_error
            if provider is None:
                raise push_provider.PushProviderConfigurationError(
                    "push provider is not configured"
                )
            provider_message_id = await provider.send(
                token=str(device_delivery["push_token"]),
                message=message,
            )
        except Exception as exc:
            status = "failed"
            error_text = str(exc)[:1000]
            failed_errors.append(error_text)
            logger.exception(
                "Push delivery failed delivery_id=%s device_id=%s",
                delivery["delivery_id"],
                device_delivery["device_id"],
            )

        await cur.execute(
            """
            update app.notification_push_device_deliveries
               set status = %s,
                   attempts = attempts + 1,
                   provider_message_id = %s,
                   last_attempt_at = clock_timestamp(),
                   error_text = %s
             where id = %s::uuid
            """,
            (
                status,
                provider_message_id,
                error_text,
                device_delivery["push_delivery_id"],
            ),
        )

    total, sent, failed = await _push_delivery_summary(cur, delivery["delivery_id"])
    if total == 0 or total == sent:
        return "sent", None
    if failed > 0:
        return "failed", (failed_errors[0] if failed_errors else "push delivery failed")
    return "failed", "push delivery did not reach all devices"


# The e-mail channel's composers, one per notification type. Adding an email
# type without adding it here now fails the delivery with a reason instead of
# quietly composing it as something else.
_EMAIL_COMPOSERS: dict[str, Any] = {
    welcome_email_service.WELCOME_EMAIL_NOTIFICATION_TYPE: (
        welcome_email_service.deliver_email_for_notification
    ),
    assessment_teacher_notice_service.TYPE: assessment_teacher_notice_service.deliver_email_for_notification,
    live_lesson_email_service.LIVE_LESSON_EMAIL_NOTIFICATION_TYPE: (
        live_lesson_email_service.deliver_email_for_notification
    ),
    intro_offer_email_service.INTRO_OFFER_EMAIL_NOTIFICATION_TYPE: (
        intro_offer_email_service.deliver_email_for_notification
    ),
    teacher_offer_campaign_email_service.TEACHER_OFFER_CAMPAIGN_NOTIFICATION_TYPE: (
        teacher_offer_campaign_email_service.deliver_email_for_notification
    ),
    credential_email_service.CREDENTIAL_EMAIL_NOTIFICATION_TYPE: (
        credential_email_service.deliver_email_for_notification
    ),
    intro_lesson_email_service.INTRO_LESSON_EMAIL_NOTIFICATION_TYPE: (
        intro_lesson_email_service.deliver_email_for_notification
    ),
    intro_start_email_service.INTRO_START_EMAIL_NOTIFICATION_TYPE: (
        intro_start_email_service.deliver_email_for_notification
    ),
    receipt_email_service.RECEIPT_NOTIFICATION_TYPE: (
        receipt_email_service.deliver_email_for_notification
    ),
}

# The reason an e-mail delivery is suppressed when the learner's answer under
# Notiser has become no between the queueing and the send moment.
EMAIL_CONSENT_DENIED_REASON = "consent_denied"


async def _email_consent_at_send_moment(cur: Any, delivery: dict[str, Any]) -> bool:
    channels = await notification_service.resolve_notification_channels(
        str(delivery.get("notification_type") or ""),
        str(delivery.get("user_id") or ""),
        conn=cur.connection,
    )
    return "email" in channels


async def _deliver(cur: Any, delivery: dict[str, Any]) -> tuple[str, str | None]:
    channel = str(delivery.get("channel") or "").strip()
    notification_type = str(delivery.get("notification_type") or "").strip()
    if notification_type == "profile_window_information":
        raise ValueError("profile information requires its dedicated dispatch owner")
    if notification_type == "course_withdrawn":
        if channel == "in_app":
            return await _deliver_in_app(delivery)
        return "failed", "course_withdrawn supports in_app delivery only"
    if channel == "push":
        return await _deliver_push(cur, delivery)
    if channel == "in_app":
        return await _deliver_in_app(delivery)
    if channel == "email":
        if dpp_email_delivery_policy.delivery_paused(notification_type):
            return "deferred", dpp_email_delivery_policy.PAUSED_REASON
        composer = _EMAIL_COMPOSERS.get(notification_type)
        if composer is None:
            return (
                "failed",
                f"no email composition for notification type "
                f"'{notification_type or 'unknown'}'",
            )
        if not await _email_consent_at_send_moment(cur, delivery):
            return "suppressed", EMAIL_CONSENT_DENIED_REASON
        return await composer(cur, delivery)
    return "failed", f"no delivery implementation for channel '{channel or 'unknown'}'"


async def _verification_idle_loop() -> None:
    while True:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            break


async def start_worker(*, verification_mode: bool = False) -> None:
    global _worker_task, _verification_mode, _worker_run_started_at
    if _worker_task is not None:
        return
    _verification_mode = verification_mode
    _worker_run_started_at = time.time()
    if verification_mode:
        _worker_task = asyncio.create_task(_verification_idle_loop())
        logger.info("Notification dispatcher started in no-write verification mode")
        return
    _worker_task = asyncio.create_task(_poll_loop())
    logger.info("Notification dispatcher started")


async def stop_worker() -> None:
    global _worker_task, _verification_mode, _worker_run_started_at
    if _worker_task is None:
        return
    _worker_task.cancel()
    try:
        await _worker_task
    except asyncio.CancelledError:
        pass
    _worker_task = None
    _verification_mode = False
    _worker_run_started_at = None
    logger.info("Notification dispatcher stopped")


async def run_once(
    *,
    limit: int = _DEFAULT_BATCH_SIZE,
    now: datetime | None = None,
) -> int:
    normalized_limit = max(1, int(limit))
    await assessment_teacher_notice_service.run_once(limit=normalized_limit)
    processed = await notification_email_dispatch_service.run_once(
        connection_pool=pool, limit=normalized_limit,
    )
    if processed >= normalized_limit:
        return processed

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        campaign_candidates = (
            await campaign_attempt_repo.list_pending_explicit_deliveries(
                conn,
                limit=normalized_limit - processed,
                max_attempts=teacher_offer_campaign_delivery_service.MAX_ATTEMPTS,
            )
        )
        await conn.commit()
    for candidate in campaign_candidates:
        processed += await teacher_offer_campaign_delivery_service.deliver_one(
            connection_pool=pool,
            candidate=candidate,
            now=now,
        )

    remaining_limit = normalized_limit - processed
    if remaining_limit <= 0:
        return processed

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        await email_dispatch_repo.lock_notification_protocol(conn=conn)
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                f"""
                select d.id::text as delivery_id,
                       d.notification_id::text as notification_id,
                       d.channel,
                       d.status,
                       d.attempts,
                       n.user_id::text as user_id,
                       n.type as notification_type,
                       n.payload_json,
                       n.dedup_key
                  from app.notification_deliveries as d
                  join app.notifications as n
                    on n.id = d.notification_id
                  join app.auth_subjects as a
                    on a.user_id = n.user_id
                   and coalesce(to_jsonb(a) ->> 'deletion_state', 'active') = 'active'
                 where d.status = 'pending'
                   and d.email_protocol_version is null
                   and not (d.channel = 'email' and %s and n.type = any(%s))
                   and not (d.channel = 'email'
                     and n.type in ('credential_issued','assessment_review')
                     and exists (select 1 from app.notification_email_protocol_control
                       where protocol_name='diploma_review_email_v1' and enabled))
                   and n.type not in ('profile_window_information','assessment_review')
                   and (n.type <> 'assessment_teacher_notice' or %s)
                   and (n.type <> 'welcome_email' or %s)
                   and d.attempts < %s
                   and (d.channel <> 'email' or {email_dispatch_repo.CREDENTIAL_EMAIL_SOURCE_PRESENT_SQL})
                   and not (
                     n.type = 'teacher_offer_campaign'
                     and n.payload_json ? 'occurrence_id'
                   )
                 order by d.attempts asc, d.id asc
                 limit %s
                 for update of d skip locked
                """,
                (
                    dpp_email_delivery_policy.delivery_paused(),
                    list(dpp_email_delivery_policy.NOTIFICATION_TYPES),
                    assessment_teacher_notice_service.ENABLED,
                    welcome_email_service.automation_started(now=now),
                    _MAX_ATTEMPTS,
                    remaining_limit,
                ),
            )
            deliveries = [dict(row) for row in await cur.fetchall()]

            for delivery in deliveries:
                try:
                    status, error_text = await _deliver(cur, delivery)
                except Exception as exc:  # pragma: no cover - defensive batch boundary
                    status = "failed"
                    if delivery["channel"] == "email" and delivery["notification_type"] in {
                        live_lesson_email_service.LIVE_LESSON_EMAIL_NOTIFICATION_TYPE,
                        teacher_offer_campaign_email_service.TEACHER_OFFER_CAMPAIGN_NOTIFICATION_TYPE,
                    }:
                        error_text = "teacher_email_delivery_failed"
                        logger.error("Teacher notification email delivery failed")
                    else:
                        error_text = str(exc)[:1000]
                        logger.exception(
                            "Notification delivery failed delivery_id=%s",
                            delivery["delivery_id"],
                        )

                if status == "deferred":
                    continue
                consumes_attempt = status != "composition_refused"
                if not consumes_attempt:
                    status = "failed"
                await cur.execute(
                    """
                    update app.notification_deliveries
                       set status = %s,
                           attempts = attempts + %s,
                           last_attempt_at = case when %s then clock_timestamp() else last_attempt_at end,
                           error_text = %s
                     where id = %s::uuid
                       and status = 'pending'
                    """,
                    (status, int(consumes_attempt), consumes_attempt, error_text, delivery["delivery_id"]),
                )
                processed += cur.rowcount

        await conn.commit()

    logger.info(
        "NOTIFICATION_DISPATCHER_RUN_SUMMARY",
        extra={"processed": processed},
    )
    return processed


async def _poll_loop() -> None:
    while True:
        try:
            await company_session_contact.purge_due()
        except Exception:
            logger.exception('Could not purge booking contact information')
        try:
            await run_once()
            for _ in range(_DEFAULT_BATCH_SIZE):
                if not await company_session_documents.dispatch_one():
                    break
            for _ in range(_DEFAULT_BATCH_SIZE):
                if not await company_session_rights.dispatch_one():
                    break
            for _ in range(_DEFAULT_BATCH_SIZE):
                if not await gift_card_mail.dispatch_one():
                    break
        except asyncio.CancelledError:
            break
        except Exception:  # pragma: no cover - defensive worker logging
            logger.error("Notification dispatcher cycle failed")
        try:
            await company_session_sms.run_batch(_DEFAULT_BATCH_SIZE)
        except Exception:
            logger.error('Could not send booking SMS')
        try:
            await company_session_performer_notices.run_batch(_DEFAULT_BATCH_SIZE)
        except Exception:
            logger.error('Could not send the provider booking notification')
        await asyncio.sleep(settings.notification_dispatcher_interval_seconds)


def get_metrics() -> dict[str, Any]:
    if _worker_run_started_at is None:
        last_error = None
    else:
        last_error = next(
            iter(
                log_buffer.list_events(
                    limit=1,
                    min_level="ERROR",
                    logger_names={__name__},
                    since_epoch_seconds=_worker_run_started_at,
                )
            ),
            None,
        )
    return {
        "worker_running": _worker_task is not None and not _worker_task.done(),
        "poll_interval_seconds": settings.notification_dispatcher_interval_seconds,
        "last_error": last_error,
        "verification_mode": _verification_mode,
        "write_suppressed": _verification_mode,
    }


async def _run_worker_forever() -> None:
    from ..db import pool

    await pool.open(wait=True)
    try:
        await start_worker()
        while True:
            await asyncio.sleep(3600)
    finally:
        await stop_worker()
        await pool.close()


if __name__ == "__main__":
    from ..logging_utils import setup_logging

    setup_logging()
    try:
        asyncio.run(_run_worker_forever())
    except KeyboardInterrupt:
        logger.info("Notification dispatcher stopped")


__all__ = [
    "EMAIL_CONSENT_DENIED_REASON",
    "get_metrics",
    "run_once",
    "start_worker",
    "stop_worker",
]
