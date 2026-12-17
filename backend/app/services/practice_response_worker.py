"""M04 durable R→Q dispatcher. Receipt references only, no private text payload.

Account/family/round/booking locks precede the lease row. A crashed worker's
bounded lease is reclaimable. Technical exhaustion records A10 escalation while
leaving the job retryable; only M04's Q service may produce counted evidence.
"""

from __future__ import annotations
import asyncio
from uuid import uuid4
from ..db import pool
from ..repositories import practice_reports as repo
from .practice_report_service import PracticeReportService
from . import credential_service, pro_activation_consumer

_task = None
_stop = None


async def claim(conn, receipt_id, *, lease_seconds=60):
    if not 10 <= lease_seconds <= 300:
        raise ValueError("invalid_lease_duration")
    receipt = await repo.one(
        conn, "select * from app.dpp_response_receipts where id=%s", (receipt_id,)
    )
    if not receipt:
        return None
    booking = await repo.booking(conn, receipt["booking_id"])
    await repo.lock_booking(conn, receipt["actor_subject_id"], booking)
    token = uuid4()
    row = await repo.one(
        conn,
        """update app.dpp_continuations set state='leased',lease_token=%s,
      lease_until=clock_timestamp()+make_interval(secs=>%s)
      where operation='qualify' and receipt_id=%s and next_attempt_at<=clock_timestamp()
      and (state in ('ready','retry') or (state='leased' and lease_until<=clock_timestamp()))
      returning receipt_id,lease_token,lease_until,attempt_count""",
        (token, lease_seconds, receipt_id),
    )
    return row


async def failed(conn, claim_row, *, escalation_after=5):
    receipt = await repo.one(
        conn,
        "select * from app.dpp_response_receipts where id=%s",
        (claim_row["receipt_id"],),
    )
    if not receipt:
        return
    booking = await repo.booking(conn, receipt["booking_id"])
    await repo.lock_booking(conn, receipt["actor_subject_id"], booking)
    updated = await repo.one(
        conn,
        """update app.dpp_continuations set state='retry',lease_token=null,lease_until=null,
      attempt_count=attempt_count+1,next_attempt_at=clock_timestamp()+make_interval(secs=>least(3600,30*power(2,least(attempt_count,7)))::integer)
      where operation='qualify' and receipt_id=%s and state='leased' and lease_token=%s returning attempt_count""",
        (claim_row["receipt_id"], claim_row["lease_token"]),
    )
    if updated:
        event = (
            "technical_escalation"
            if updated["attempt_count"] >= escalation_after
            else "retry"
        )
        await conn.execute(
            "insert into app.dpp_response_processing_events(receipt_id,event_kind) values(%s,%s)",
            (claim_row["receipt_id"], event),
        )


async def run_once(*, batch_size=20, lease_seconds=60, process=None):
    if not 1 <= batch_size <= 100 or not 10 <= lease_seconds <= 300:
        raise ValueError("invalid_worker_bounds")
    async with pool.connection() as conn:
        candidates = await repo.many(
            conn,
            """select receipt_id from app.dpp_continuations
          where operation='qualify' and next_attempt_at<=clock_timestamp()
          and (state in ('ready','retry') or (state='leased' and lease_until<=clock_timestamp()))
          order by next_attempt_at,id limit %s""",
            (batch_size,),
        )
    completed = 0
    for candidate in candidates:
        row = None
        try:
            async with pool.connection() as conn:
                async with conn.transaction():
                    row = await claim(
                        conn, candidate["receipt_id"], lease_seconds=lease_seconds
                    )
            if row is None:
                continue
            async with pool.connection() as conn:
                async with conn.transaction():

                    async def apply():
                        if process is None:
                            # M05: CRED's issuer runs inside this very Q transaction.
                            await PracticeReportService(
                                conn, issuer=credential_service.issue_on_last_qualification
                            ).process_receipt(
                                row["receipt_id"], lease_token=row["lease_token"]
                            )
                        else:
                            await process(conn, row)

                    await asyncio.wait_for(apply(), timeout=min(30, lease_seconds - 2))
            completed += 1
            pro_activation_consumer.wakeup()
        except asyncio.CancelledError:
            # Cancellation rolls Q back; the durable lease is reclaimed after
            # its bounded expiry without needing an in-memory wakeup signal.
            raise
        except Exception:
            # Never log exception text/SQL. If this recovery write also fails,
            # the committed lease itself remains the durable retry mechanism.
            if row is not None:
                try:
                    async with pool.connection() as conn:
                        async with conn.transaction():
                            await failed(conn, row)
                except Exception:
                    pass
    return completed


async def _loop(verification_mode):
    while not _stop.is_set():
        if not verification_mode:
            try:
                await run_once()
            except Exception:
                # Queue durability, not logs, carries the continuation.
                pass
        try:
            await asyncio.wait_for(_stop.wait(), timeout=15)
        except TimeoutError:
            pass


async def start_worker(*, verification_mode=False):
    global _task, _stop
    if _task is not None and not _task.done():
        return
    _stop = asyncio.Event()
    _task = asyncio.create_task(
        _loop(verification_mode), name="dpp-practice-response-worker"
    )


async def stop_worker():
    global _task, _stop
    if _task is None:
        return
    _stop.set()
    _task.cancel()
    try:
        await _task
    except asyncio.CancelledError:
        pass
    _task = None
    _stop = None
