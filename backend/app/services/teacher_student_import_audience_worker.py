"""Refresh canonical audiences after an approved import's committed access grant."""
from __future__ import annotations

import asyncio
from contextlib import suppress
import logging
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from psycopg.rows import dict_row

from .. import schemas
from ..config import settings
from ..db import pool
from ..repositories.gathering_lifecycle_derivation import has_begun_sql, is_live_now_sql
from .audience_resolution_service import resolve_audience_in_transaction

logger = logging.getLogger(__name__)
DEFAULT_POLL_INTERVAL_SECONDS = 30.0
DEFAULT_BATCH_SIZE = 25
_worker_task: asyncio.Task[None] | None = None


class _AudienceRefreshIncomplete(RuntimeError):
    pass


async def _refresh_recipient(conn: Any, row: dict[str, Any]) -> None:
    teacher_id = str(row["teacher_id"])
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            SELECT g.id::text AS gathering_id
              FROM app.gatherings AS g
             WHERE g.teacher_subject_id = %s::uuid
               AND g.lifecycle_status = 'scheduled'
               AND (
                 {is_live_now_sql('g')}
                 OR (g.scheduled_end_at > clock_timestamp() AND NOT {has_begun_sql('g')})
               )
             ORDER BY g.id
            """,
            (teacher_id,),
        )
        gatherings = await cur.fetchall()
    for gathering in gatherings:
        gathering_id = str(gathering["gathering_id"])
        request_id = str(uuid5(
            NAMESPACE_URL,
            f"aveli:teacher-student-import:{row['recipient_id']}:{gathering_id}:{int(row['attempts']) + 1}",
        ))
        result = await resolve_audience_in_transaction(
            gathering_id,
            schemas.StudioAudienceResolutionRequest(request_id=request_id),
            teacher_id=teacher_id,
            conn=conn,
        )
        if str(result.resolution.get("resolution_status")) != "current":
            raise _AudienceRefreshIncomplete()


async def run_once(
    *, batch_size: int = DEFAULT_BATCH_SIZE, db: Any | None = None,
    verification_mode: bool = False,
) -> int:
    if verification_mode or settings.runtime_verify_no_write:
        return 0
    limit = min(DEFAULT_BATCH_SIZE, max(1, int(batch_size)))
    completed = 0
    handle = pool if db is None else db
    async with handle.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    """
                    SELECT recipient_id::text AS recipient_id,
                           teacher_id::text AS teacher_id, attempts
                      FROM app.teacher_student_import_audience_refreshes
                     WHERE completed_at IS NULL
                     ORDER BY attempts, created_at, recipient_id
                     LIMIT %s
                     FOR UPDATE SKIP LOCKED
                    """,
                    (limit,),
                )
                rows = [dict(row) for row in await cur.fetchall()]
            for row in rows:
                failure_code = None
                try:
                    # Roll back every resolution for this recipient on partial failure.
                    async with conn.transaction():
                        await _refresh_recipient(conn, row)
                except asyncio.CancelledError:
                    raise
                except _AudienceRefreshIncomplete:
                    failure_code = "audience_resolution_not_current"
                except Exception:
                    failure_code = "audience_refresh_failed"
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        UPDATE app.teacher_student_import_audience_refreshes
                           SET attempts = attempts + 1,
                               last_error_code = %s,
                               completed_at = CASE WHEN %s::text IS NULL
                                   THEN clock_timestamp() ELSE NULL END
                         WHERE recipient_id = %s::uuid
                           AND completed_at IS NULL
                        """,
                        (failure_code, failure_code, row["recipient_id"]),
                    )
                if failure_code is None:
                    completed += 1
                else:
                    logger.warning(
                        "teacher_student_import_audience_retry recipient_id=%s code=%s",
                        row["recipient_id"], failure_code,
                    )
    return completed


async def _poll_loop(*, poll_interval_seconds: float, batch_size: int) -> None:
    while True:
        try:
            await run_once(batch_size=batch_size)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("teacher_student_import_audience_cycle_failed")
        await asyncio.sleep(poll_interval_seconds)


async def start_worker(
    *, verification_mode: bool = False,
    poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> None:
    global _worker_task
    if verification_mode or settings.runtime_verify_no_write:
        return
    if _worker_task is not None and not _worker_task.done():
        return
    _worker_task = asyncio.create_task(
        _poll_loop(
            poll_interval_seconds=max(1.0, float(poll_interval_seconds)),
            batch_size=min(DEFAULT_BATCH_SIZE, max(1, int(batch_size))),
        ),
        name="teacher-student-import-audience",
    )


async def stop_worker() -> None:
    global _worker_task
    task = _worker_task
    _worker_task = None
    if task is not None:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
