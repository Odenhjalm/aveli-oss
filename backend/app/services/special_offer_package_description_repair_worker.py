
from __future__ import annotations

import asyncio
import logging
from typing import Any

from psycopg.rows import dict_row

from ..config import settings
from ..db import pool
from .special_offer_course_dependency_guard import (
    REASON_CODE as COURSE_DEPENDENCY_REASON_CODE,
    _PROTECTED_OFFER_PREDICATE_SQL,
)

logger = logging.getLogger(__name__)

DEFAULT_POLL_INTERVAL_SECONDS = 300
DEFAULT_BATCH_SIZE = 10

_worker_task: asyncio.Task[None] | None = None


# Select offers whose most recent binding event is a qualifying unbind.
_CANDIDATE_SQL = f"""
    with latest_binding as (
      select distinct on (be.special_offer_id)
             be.special_offer_id,
             be.binding_status,
             be.reason_code,
             be.occurred_at
        from app.special_offer_package_description_binding_events as be
       order by be.special_offer_id, be.event_sequence desc
    )
    select lb.special_offer_id::text as special_offer_id,
           so.teacher_id::text as teacher_id,
           so.offer_class::text as offer_class,
           lb.occurred_at as unbound_at
      from latest_binding as lb
      join app.special_offers as so
        on so.id = lb.special_offer_id
     where lb.binding_status = 'unbound'
       and lb.reason_code = %(reason_code)s
       and {_PROTECTED_OFFER_PREDICATE_SQL}
     order by lb.occurred_at asc, lb.special_offer_id asc
     limit %(limit)s
"""


async def _list_candidate_rows(cur: Any, *, limit: int) -> list[dict[str, Any]]:
    await cur.execute(
        _CANDIDATE_SQL,
        {"reason_code": COURSE_DEPENDENCY_REASON_CODE, "limit": limit},
    )
    return [dict(row) for row in await cur.fetchall()]


async def run_once(
    *,
    batch_size: int | None = None,
    db: Any | None = None,
) -> int:
    # Import the service lazily to avoid loading provider and moderation dependencies at startup.
    from .special_offer_package_description_service import (
        generate_special_offer_package_description,
    )
    from .special_offers_service import SpecialOfferDomainError, _connection_scope

    limit = max(
        1,
        int(
            batch_size
            or settings.special_offer_package_description_repair_worker_batch_size
        ),
    )
    repaired = 0
    handle = pool if db is None else db

    async with _connection_scope(handle) as conn:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            rows = await _list_candidate_rows(cur, limit=limit)

    for row in rows:
        special_offer_id = str(row["special_offer_id"])
        teacher_id = str(row.get("teacher_id") or "").strip()
        if not teacher_id:
            # Ownership checks require a teacher ID before any write.
            logger.warning(
                "special_offer_package_description_repair_skipped",
                extra={
                    "special_offer_package_description_repair": {
                        "event_type": "repair_skipped",
                        "special_offer_id": special_offer_id,
                        "reason": "offer_has_no_teacher_id",
                    }
                },
            )
            continue
        try:
            result = await generate_special_offer_package_description(
                handle,
                special_offer_id=special_offer_id,
                teacher_id=teacher_id,
                actor_subject_id=teacher_id,
                bind_current=True,
                regenerate=True,
                # Include the unbinding timestamp in the idempotency key so interrupted cycles can resume.
                request_id=(
                    "package-description-repair:"
                    f"{special_offer_id}:{row['unbound_at'].isoformat()}"
                ),
            )
        except SpecialOfferDomainError as exc:
            logger.warning(
                "special_offer_package_description_repair_failed",
                extra={
                    "special_offer_package_description_repair": {
                        "event_type": "repair_failed",
                        "special_offer_id": special_offer_id,
                        "offer_class": row.get("offer_class"),
                        "error_code": exc.code,
                    }
                },
            )
            continue
        except Exception:
            logger.exception(
                "special_offer_package_description_repair_errored",
                extra={
                    "special_offer_package_description_repair": {
                        "event_type": "repair_errored",
                        "special_offer_id": special_offer_id,
                    }
                },
            )
            continue

        bound = bool(result.get("current_binding_applied"))
        if bound:
            repaired += 1
        logger.info(
            "special_offer_package_description_repair_completed",
            extra={
                "special_offer_package_description_repair": {
                    "event_type": "repair_completed",
                    "special_offer_id": special_offer_id,
                    "offer_class": row.get("offer_class"),
                    "generation_id": result.get("generation_id"),
                    "moderation_status": result.get("moderation_status"),
                    "current_binding_applied": bound,
                    # A moderation rejection leaves the offer queued for attention.
                    "still_unbound": not bound,
                }
            },
        )

    return repaired


async def _poll_loop(*, poll_interval_seconds: int, batch_size: int) -> None:
    while True:
        try:
            await run_once(batch_size=batch_size)
        except asyncio.CancelledError:
            raise
        except Exception:
            # Keep the loop running after a failed cycle so the next cycle can retry.
            logger.exception("special_offer_package_description_repair_cycle_failed")
        await asyncio.sleep(poll_interval_seconds)


async def start_worker(
    *,
    enabled: bool | None = None,
    poll_interval_seconds: int | None = None,
    batch_size: int | None = None,
) -> None:
    """Start the repair worker when enabled, falling back to configuration."""
    global _worker_task
    is_enabled = (
        settings.special_offer_package_description_repair_worker_enabled
        if enabled is None
        else enabled
    )
    if not is_enabled:
        logger.info(
            "special_offer_package_description_repair_worker_disabled",
            extra={
                "special_offer_package_description_repair": {
                    "event_type": "worker_not_started",
                    "result": "disabled",
                    "repair_objective_unmet": True,
                }
            },
        )
        return
    if _worker_task is not None and not _worker_task.done():
        return
    interval = int(
        poll_interval_seconds
        or settings.special_offer_package_description_repair_worker_interval_seconds
    )
    size = int(
        batch_size
        or settings.special_offer_package_description_repair_worker_batch_size
    )
    _worker_task = asyncio.create_task(
        _poll_loop(poll_interval_seconds=interval, batch_size=size)
    )
    logger.info(
        "special_offer_package_description_repair_worker_started",
        extra={
            "special_offer_package_description_repair": {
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


__all__ = [
    "DEFAULT_BATCH_SIZE",
    "DEFAULT_POLL_INTERVAL_SECONDS",
    "run_once",
    "start_worker",
    "stop_worker",
]
