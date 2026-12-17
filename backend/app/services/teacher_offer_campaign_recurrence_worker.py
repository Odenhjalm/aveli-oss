
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from psycopg.rows import dict_row

from ..config import settings
from ..db import pool
from ..repositories import (
    teacher_offer_campaign_occurrence_materialization as materialization_repo,
)
from ..repositories import teacher_offer_campaign_completion as completion_repo
from ..repositories import teacher_offer_campaign_delivery_attempts as attempt_repo
from ..repositories import teacher_offer_campaigns as campaign_repo
from ..repositories import teacher_offer_campaign_supplements as supplement_repo
from . import notification_service
from .teacher_offer_campaign_service import (
    CAMPAIGN_NOTIFICATION_TYPE,
    summarize_audience,
)

logger = logging.getLogger(__name__)

DEFAULT_POLL_INTERVAL_SECONDS = 30.0
DEFAULT_BATCH_SIZE = 10

_worker_task: asyncio.Task[None] | None = None
_letter_image_task: asyncio.Task[None] | None = None


def _dedup_key(*, campaign_id: str, occurrence_id: str, user_id: str) -> str:
    return f"teacher_offer_campaign:{campaign_id}:{occurrence_id}:{user_id}"


async def _refresh_occurrence_audience(
    conn: Any, *, campaign_id: str, campaign: dict[str, Any]
) -> list[dict[str, Any]]:
    """Resolve the selected audience inside this occurrence's locked transaction.

    The start ledger is retained. Newly seen identities are appended, while
    each occurrence uses current membership, address and ownership results.
    """
    rows = await campaign_repo.resolve_audience(
        conn,
        audience_kind=str(campaign["audience_kind"]),
        teacher_id=str(campaign["teacher_id"]),
        special_offer_id=str(campaign["special_offer_id"]),
    )
    from .teacher_offer_campaign_email_service import address_has_known_delivery_blocker
    invalid = {str(r["user_id"]) for r in rows if r.get("email")
               and address_has_known_delivery_blocker(str(r["email"]))}
    rows = [{**r, "email": None} if str(r["user_id"]) in invalid else r for r in rows]
    summary, current = summarize_audience(rows)
    for recipient in current:
        if recipient["user_id"] in invalid and recipient["outcome"] == "no_email":
            recipient["outcome_reason"] = "recipient_email_address_invalid"
    stored = await materialization_repo.list_frozen_recipients(
        conn, campaign_id=campaign_id
    )
    known = {str(row["user_id"]) for row in stored}
    supplement_users = await supplement_repo.selected_recipient_ids(
        conn, campaign_id=campaign_id
    )
    additions = [
        row
        for row in current
        if row["user_id"] not in known and row["user_id"] not in supplement_users
    ]
    if additions:
        await campaign_repo.append_recipients(
            conn, campaign_id=campaign_id, recipients=additions
        )
        stored = await materialization_repo.list_frozen_recipients(
            conn, campaign_id=campaign_id
        )
    await campaign_repo.update_audience_counts(
        conn,
        campaign_id=campaign_id,
        audience_total=summary.total,
        audience_suppressed_ownership=summary.suppressed_ownership,
        audience_reachable=summary.reachable,
    )
    current_by_user = {row["user_id"]: row for row in current}
    return [
        {
            **stored_row,
            "outcome": current_by_user[user_id]["outcome"],
            "outcome_reason": current_by_user[user_id]["outcome_reason"],
            "has_usable_email": current_by_user[user_id]["outcome"] != "no_email",
        }
        for stored_row in stored
        if (user_id := str(stored_row["user_id"])) in current_by_user
    ]


async def _materialize_occurrence(
    conn: Any,
    *,
    occurrence_id: str,
    now: datetime,
    recovery_user_ids: frozenset[str] | None = None,
    recovery_source_occurrence_id: str | None = None,
    recovery_include_current_audience: bool = False,
) -> bool:
    if (recovery_user_ids is None) != (recovery_source_occurrence_id is None):
        raise ValueError("campaign_recovery_scope_incomplete")
    campaign_id = await materialization_repo.find_occurrence_campaign_id(
        conn,
        occurrence_id=occurrence_id,
    )
    if campaign_id is None:
        return False

    # Canonical lock order for every lifecycle act: campaign, occurrence,
    # delivery. Cancellation therefore cannot pass while this transaction is
    # deciding whether it may create actionable deliveries.
    campaign = await campaign_repo.get_campaign(conn, campaign_id, for_update=True)
    if campaign is None:
        return False
    occurrence = await materialization_repo.get_occurrence_for_update(
        conn,
        campaign_id=campaign_id,
        occurrence_id=occurrence_id,
    )
    if occurrence is None or str(occurrence["lifecycle_status"]) != "planned":
        return False
    if occurrence.get("draft_removed_at") is not None:
        return False
    if (
        str(campaign.get("content_source_kind")) != "occurrence"
        or str(campaign.get("lifecycle_status")) != "sending"
    ):
        return False
    if now < occurrence["due_at"]:
        return False

    if now >= occurrence["send_until_at"] or now >= campaign["ends_at"]:
        moved = await materialization_repo.mark_occurrence_missed(
            conn,
            campaign_id=campaign_id,
            occurrence_id=occurrence_id,
            missed_at=now,
        )
        if moved:
            await completion_repo.reconcile_campaign_completion(
                conn,
                campaign_id=campaign_id,
                completed_at=now,
            )
        return moved

    # A campaign-wide stale preview must not fan out into recipient failures.
    # Retain planned status within the window; normal expiry still marks missed.
    from . import teacher_offer_campaign_email_service as campaign_email
    from . import education_package_campaign_service as education
    async with conn.cursor(row_factory=dict_row) as cur:
        row = await campaign_email._load_campaign_row(cur, campaign_id)
        if row and row.get("terms_version") == "education_package_v3":
            try:
                snapshot = await education.current_snapshot(cur, row)
                await education.require_current_preview(cur, row, snapshot)
            except ValueError:
                logger.warning("campaign_occurrence_held_before_materialization")
                return False

    if occurrence.get("supplement_id"):
        # A reviewed supplement introduction chooses its own current cohort.
        recipients = await materialization_repo.list_frozen_recipients(
            conn, campaign_id=campaign_id
        )
    else:
        recipients = await _refresh_occurrence_audience(
            conn, campaign_id=campaign_id, campaign=campaign
        )
    recipients = await supplement_repo.occurrence_audience(
        conn,
        campaign_id=campaign_id,
        occurrence=occurrence,
        now=now,
        original=recipients,
    )
    if recovery_user_ids is not None and not recovery_include_current_audience:
        recipients = [r for r in recipients if str(r["user_id"]) in recovery_user_ids]
    actionable_count = 0
    for recipient in recipients:
        user_id = str(recipient["user_id"])
        base_outcome = str(recipient.get("outcome") or "")
        outcome = base_outcome
        reason = str(recipient.get("outcome_reason") or "").strip() or None
        notification_id: str | None = None

        if base_outcome == "queued":
            suppressed, suppression_reason = (
                await campaign_repo.read_campaign_suppression(
                    conn,
                    user_id=user_id,
                    special_offer_id=str(campaign["special_offer_id"]),
                )
            )
            if suppressed:
                outcome = "suppressed_ownership"
                reason = suppression_reason or "suppressed_at_materialization"
            elif not bool(recipient.get("has_usable_email")):
                outcome = "no_email"
                reason = "recipient_email_missing_at_materialization"
            else:
                notification = await notification_service.create_notification(
                    user_id,
                    CAMPAIGN_NOTIFICATION_TYPE,
                    {
                        "campaign_id": campaign_id,
                        "occurrence_id": occurrence_id,
                    },
                    (f"teacher_offer_campaign:recovery:{recovery_source_occurrence_id}:{user_id}"
                     if recovery_source_occurrence_id else _dedup_key(
                        campaign_id=campaign_id,
                        occurrence_id=occurrence_id,
                        user_id=user_id,
                    )),
                    conn=conn,
                )
                if notification.delivery_count == 0:
                    outcome = "suppressed_consent"
                    reason = "member_opted_out_at_materialization"
                else:
                    outcome = "eligible"
                    reason = None
                    notification_id = str(notification.notification["id"])
                    actionable_count += 1
        elif base_outcome not in {
            "suppressed_sequence",
            "suppressed_ownership",
            "suppressed_consent",
            "no_email",
        }:
            # Unknown audience evidence is not promoted to eligibility.
            outcome = "no_email"
            reason = "base_recipient_outcome_unusable"

        await materialization_repo.insert_occurrence_recipient(
            conn,
            campaign_id=campaign_id,
            occurrence_id=occurrence_id,
            base_recipient_id=recipient["base_recipient_id"],
            supplement_recipient_id=recipient.get("supplement_recipient_id"),
            user_id=user_id,
            eligibility_outcome=outcome,
            eligibility_reason=reason,
            eligibility_evaluated_at=now,
            notification_id=notification_id,
        )

    if actionable_count == 0:
        moved = await completion_repo.mark_planned_occurrence_completed_without_work(
            conn,
            campaign_id=campaign_id,
            occurrence_id=occurrence_id,
            completed_at=now,
        )
        if moved:
            await completion_repo.reconcile_campaign_completion(
                conn,
                campaign_id=campaign_id,
                completed_at=now,
            )
    else:
        moved = await materialization_repo.mark_occurrence_materialized(
            conn,
            campaign_id=campaign_id,
            occurrence_id=occurrence_id,
            materialized_at=now,
        )
    if not moved:
        raise RuntimeError("occurrence lifecycle changed during materialization")
    return True


async def run_once(
    *,
    now: datetime | None = None,
    batch_size: int | None = None,
) -> int:
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("recurrence materialization time must include timezone")
    limit = max(
        1,
        int(batch_size or settings.teacher_offer_campaign_recurrence_worker_batch_size),
    )

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        candidates = await materialization_repo.list_due_occurrence_ids(
            conn,
            now=current_time,
            limit=limit,
        )
        await conn.commit()

    processed = 0
    for occurrence_id in candidates:
        try:
            async with pool.connection() as conn:  # type: ignore[attr-defined]
                campaign_id = await materialization_repo.find_occurrence_campaign_id(
                    conn,
                    occurrence_id=occurrence_id,
                )
                if campaign_id is None:
                    await conn.commit()
                    continue
                await attempt_repo.acquire_campaign_serialization(
                    conn,
                    campaign_id=campaign_id,
                )
                try:
                    if await _materialize_occurrence(
                        conn,
                        occurrence_id=occurrence_id,
                        now=current_time,
                    ):
                        processed += 1
                    await conn.commit()
                finally:
                    await attempt_repo.release_campaign_serialization(
                        conn,
                        campaign_id=campaign_id,
                    )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.error("teacher_offer_campaign_occurrence_materialization_failed")

    logger.info(
        "TEACHER_OFFER_CAMPAIGN_RECURRENCE_RUN_SUMMARY",
        extra={"candidate_count": len(candidates), "processed_count": processed},
    )
    return processed


async def _poll_loop(*, poll_interval_seconds: float, batch_size: int) -> None:
    while True:
        try:
            await run_once(batch_size=batch_size)
        except asyncio.CancelledError:
            break
        except Exception:
            logger.error("Teacher campaign recurrence worker cycle failed")
        await asyncio.sleep(poll_interval_seconds)


async def _letter_image_prewarm_loop(*, poll_interval_seconds: float) -> None:
    """Keep the crops of letters due within 48 h made and verified.

    The first tick runs at once, so the crop exists minutes after a deploy.
    Every failure is logged and retried on the next tick; nothing here can
    stop a letter, which falls back to the source art on its own.
    """
    from . import teacher_offer_campaign_letter_image_service as letter_images

    while True:
        try:
            await letter_images.prewarm_due_letter_images()
        except asyncio.CancelledError:
            break
        except Exception:
            logger.error("teacher_offer_campaign_letter_image_prewarm_failed")
        await asyncio.sleep(poll_interval_seconds)


async def start_worker(
    *,
    poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> None:
    global _worker_task, _letter_image_task
    if _worker_task is not None:
        return
    _worker_task = asyncio.create_task(
        _poll_loop(
            poll_interval_seconds=max(0.25, float(poll_interval_seconds)),
            batch_size=max(1, int(batch_size)),
        )
    )
    if _letter_image_task is None:
        from . import teacher_offer_campaign_letter_image_service as letter_images

        _letter_image_task = asyncio.create_task(
            _letter_image_prewarm_loop(
                poll_interval_seconds=letter_images.PREWARM_INTERVAL_SECONDS,
            )
        )
    logger.info("Teacher campaign recurrence worker started")


async def stop_worker() -> None:
    global _worker_task, _letter_image_task
    tasks = [task for task in (_worker_task, _letter_image_task) if task is not None]
    if not tasks:
        return
    for task in tasks:
        task.cancel()
    for task in tasks:
        try:
            await task
        except asyncio.CancelledError:
            pass
    _worker_task = None
    _letter_image_task = None
    logger.info("Teacher campaign recurrence worker stopped")


__all__ = ["run_once", "start_worker", "stop_worker"]
