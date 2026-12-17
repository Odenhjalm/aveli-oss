from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from ..config import settings
from ..db import pool
from ..repositories import teacher_offer_campaign_completion as completion_repo
from ..repositories import teacher_offer_campaign_delivery_attempts as attempt_repo
from ..repositories import teacher_offer_campaigns as campaign_repo
from . import special_offers_service

logger = logging.getLogger(__name__)

ARCHIVE_REASON_CODE = "campaign_window_elapsed"

DEFAULT_POLL_INTERVAL_SECONDS = 300
DEFAULT_BATCH_SIZE = 50

_worker_task: asyncio.Task[None] | None = None


async def _archive_offer_for_campaign(campaign: dict) -> tuple[bool, bool]:
    """Return (may_mark_elapsed, archive_count_increment)."""
    campaign_id = str(campaign["id"])
    special_offer_id = str(campaign["special_offer_id"])
    try:
        await special_offers_service.archive_offer(
            pool,
            special_offer_id=special_offer_id,
            teacher_id=str(campaign["teacher_id"]),
            actor_subject_id=None,
            reason_code=ARCHIVE_REASON_CODE,
            request_id=f"campaign_elapse:{campaign_id}",
            metadata={
                "campaign_id": campaign_id,
                "campaign_ends_at": campaign["ends_at"].isoformat(),
                "actor_kind": "system",
            },
        )
    except special_offers_service.SpecialOfferDomainError as exc:
        if exc.code in {"special_offer_not_found", "offer_not_owned"}:
            logger.warning(
                "teacher_offer_campaign_expiry_offer_unavailable",
                extra={
                    "teacher_offer_campaign": {
                        "event_type": "expiry_offer_unavailable",
                        "campaign_id": campaign_id,
                        "special_offer_id": special_offer_id,
                        "code": exc.code,
                    }
                },
            )
            return True, False
        logger.exception(
            "teacher_offer_campaign_expiry_archive_failed",
            extra={
                "teacher_offer_campaign": {
                    "event_type": "expiry_archive_failed",
                    "campaign_id": campaign_id,
                    "special_offer_id": special_offer_id,
                    "code": exc.code,
                    "retried_on_next_cycle": True,
                }
            },
        )
        return False, False
    return True, True


async def _expire_explicit_campaign(
    *,
    candidate: dict,
    current_time: datetime,
) -> tuple[bool, bool]:
    """Serialize hard expiry against materialization, delivery, and cancel."""
    campaign_id = str(candidate["id"])
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        await attempt_repo.acquire_campaign_serialization(
            conn,
            campaign_id=campaign_id,
        )
        try:
            campaign = await campaign_repo.get_campaign(
                conn,
                campaign_id,
                for_update=True,
            )
            if (
                campaign is None
                or str(campaign.get("content_source_kind")) != "occurrence"
                or str(campaign.get("lifecycle_status"))
                not in {"draft", "sending", "sent"}
                or campaign["ends_at"] > current_time
            ):
                await conn.commit()
                return False, False

            may_mark_elapsed, count_archive = await _archive_offer_for_campaign(campaign)
            if not may_mark_elapsed:
                await conn.rollback()
                return False, False

            await completion_repo.finalize_expired_occurrence_work(
                conn,
                campaign_id=campaign_id,
                expired_at=current_time,
            )
            moved = await campaign_repo.set_lifecycle_status(
                conn,
                campaign_id=campaign_id,
                next_status="elapsed",
                expected_current=("draft", "sending", "sent"),
                stamp_column="elapsed_at",
            )
            await conn.commit()
            return moved, bool(moved and count_archive)
        finally:
            await attempt_repo.release_campaign_serialization(
                conn,
                campaign_id=campaign_id,
            )


async def run_once(
    *,
    now: datetime | None = None,
    batch_size: int | None = None,
) -> int:
    """Process a bounded batch and return the number of offers archived."""
    current_time = now or datetime.now(timezone.utc)
    limit = max(
        1,
        int(batch_size or settings.teacher_offer_campaign_expiry_worker_batch_size),
    )
    archived = 0

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        campaigns = await campaign_repo.list_elapsed_campaigns(
            conn,
            now=current_time,
            limit=limit,
        )
        await conn.commit()

    for campaign in campaigns:
        campaign_id = str(campaign["id"])
        if str(campaign.get("content_source_kind")) == "occurrence":
            try:
                _moved, count_archive = await _expire_explicit_campaign(
                    candidate=campaign,
                    current_time=current_time,
                )
                archived += int(count_archive)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "teacher_offer_campaign_expiry_cycle_item_failed",
                    extra={
                        "teacher_offer_campaign": {
                            "event_type": "expiry_item_failed",
                            "campaign_id": campaign_id,
                            "retried_on_next_cycle": True,
                        }
                    },
                )
            continue

        try:
            may_mark_elapsed, count_archive = await _archive_offer_for_campaign(campaign)
            if not may_mark_elapsed:
                continue
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "teacher_offer_campaign_expiry_cycle_item_failed",
                extra={
                    "teacher_offer_campaign": {
                        "event_type": "expiry_item_failed",
                        "campaign_id": campaign_id,
                        "retried_on_next_cycle": True,
                    }
                },
            )
            continue
        else:
            archived += int(count_archive)

        async with pool.connection() as conn:  # type: ignore[attr-defined]
            await campaign_repo.set_lifecycle_status(
                conn,
                campaign_id=campaign_id,
                next_status="elapsed",
                expected_current=("draft", "sending", "sent"),
                stamp_column="elapsed_at",
            )
            await conn.commit()

    logger.info(
        "TEACHER_OFFER_CAMPAIGN_EXPIRY_WORKER_RUN_SUMMARY",
        extra={"archived_offers": archived, "swept_campaigns": len(campaigns)},
    )
    return archived


async def _poll_loop(*, poll_interval_seconds: int, batch_size: int) -> None:
    while True:
        try:
            await run_once(batch_size=batch_size)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("teacher_offer_campaign_expiry_cycle_failed")
        await asyncio.sleep(poll_interval_seconds)


async def start_worker(
    *,
    enabled: bool | None = None,
    poll_interval_seconds: int | None = None,
    batch_size: int | None = None,
) -> None:
    global _worker_task
    is_enabled = (
        settings.teacher_offer_campaign_expiry_worker_enabled
        if enabled is None
        else enabled
    )
    if not is_enabled:
        logger.info(
            "teacher_offer_campaign_expiry_worker_disabled",
            extra={
                "teacher_offer_campaign": {
                    "event_type": "worker_not_started",
                    "result": "disabled",
                    # Report at startup when automatic archival is disabled.
                    "expiry_objective_unmet": True,
                }
            },
        )
        return
    if _worker_task is not None and not _worker_task.done():
        return
    interval = int(
        poll_interval_seconds
        or settings.teacher_offer_campaign_expiry_worker_interval_seconds
    )
    size = int(
        batch_size or settings.teacher_offer_campaign_expiry_worker_batch_size
    )
    _worker_task = asyncio.create_task(
        _poll_loop(poll_interval_seconds=interval, batch_size=size)
    )
    logger.info(
        "teacher_offer_campaign_expiry_worker_started",
        extra={
            "teacher_offer_campaign": {
                "event_type": "worker_started",
                "poll_interval_seconds": interval,
                "batch_size": size,
            }
        },
    )


async def stop_worker() -> None:
    global _worker_task
    task = _worker_task
    _worker_task = None
    if task is None or task.done():
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception:
        logger.exception("teacher_offer_campaign_expiry_worker_stop_failed")


__all__ = [
    "ARCHIVE_REASON_CODE",
    "DEFAULT_BATCH_SIZE",
    "DEFAULT_POLL_INTERVAL_SECONDS",
    "run_once",
    "start_worker",
    "stop_worker",
]
