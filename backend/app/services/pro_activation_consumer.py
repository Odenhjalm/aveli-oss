
import asyncio
import logging
from collections import Counter
from uuid import uuid4

from ..db import pool
from ..repositories import pro as repo

logger = logging.getLogger(__name__)
SWEEP_SECONDS = 30
MAX_ATTEMPTS = 5
_task = None
_wake = None
_stop = None


def wakeup():
    if _wake is not None:
        _wake.set()


async def _teacher(conn, user_id):
    row = await repo.subject(conn, user_id)
    return bool(row and row["role"] == "teacher")


async def save_rights(conn, user_id, status_event_id):
    saved = 0
    if await _teacher(conn, user_id):
        return 0
    for credential in await repo.active_credentials(conn, user_id):
        if await repo.right_for_credential(conn, credential["id"]) is None \
                and await repo.live_right(conn, user_id, credential["course_family_id"]) is None:
            await repo.insert_right(conn, user_id, credential["course_family_id"], credential["id"], status_event_id)
            saved += 1
    return saved


async def try_activate(conn, user_id, *, cause, credential_event_id=None, other_source_ref=None):
    user_id = str(user_id)
    if await repo.stored_status(conn, user_id) != "reviewed":
        return False
    subject = await repo.subject(conn, user_id)
    if not subject or subject["deletion_state"] != "active" or subject["role"] == "teacher":
        return False
    if not await repo.active_credentials(conn, user_id):
        return False
    event = await repo.insert_status_event(
        conn, user_id, "active", cause,
        credential_event_id=credential_event_id if cause == "issued" else None,
        other_source_ref=other_source_ref if cause != "issued" else None)
    await save_rights(conn, user_id, event["id"])
    return True


async def process_event(conn, event):
    """Effects of one credential event under the subject lock; returns a status class."""
    user_id = str(event["user_id"])
    await repo.lock(conn, [user_id])
    if await repo.position(conn, event["event_id"]):
        return "already_processed"
    if event["event"] == "issued":
        attempted = await repo.stored_status(conn, user_id) == "reviewed"
        if attempted and await try_activate(conn, user_id, cause="issued", credential_event_id=event["event_id"]):
            status = "succeeded"
        else:
            credential = await repo.credential(conn, event["credential_id"])
            if (await repo.stored_status(conn, user_id) == "active" and credential["status"] == "active"
                    and await repo.right_for_credential(conn, credential["id"]) is None
                    and await repo.live_right(conn, user_id, credential["course_family_id"]) is None
                    and not await _teacher(conn, user_id)):
                end = await repo.status_end(conn, user_id)
                await repo.insert_right(conn, user_id, credential["course_family_id"], credential["id"], end["id"])
            status = "not_applicable" if attempted else "no_activation_due"
    else:
        right = await repo.right_for_credential(conn, event["credential_id"])
        if right is not None and right["ended_at"] is None:
            await repo.end_right(conn, right["id"], "credential_revoked")
        if await repo.stored_status(conn, user_id) == "active" and not await repo.active_credentials(conn, user_id):
            await repo.insert_status_event(conn, user_id, "reviewed", "revoked", credential_event_id=event["event_id"])
        status = "not_applicable"
    await repo.insert_position(conn, "credential_" + event["event"], event["credential_id"], event["event_id"])
    return status


async def consume_event(event_id, *, counts=None):
    """One event in its own transaction; failures are logged as attempts and retried later."""
    counts = counts if counts is not None else Counter()
    async with pool.connection() as conn:
        event = await repo.credential_event(conn, event_id)
    if event is None or event["event"] not in ("issued", "revoked"):
        counts["ignored"] += 1
        return counts
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                status = await asyncio.wait_for(process_event(conn, event), timeout=20)
                # An attempt row (C4-A12) only when an activation was actually due; a
                # diploma for an account that never chose Pro leaves only the position (A09).
                if event["event"] == "issued" and status in ("succeeded", "not_applicable"):
                    attempt_no = await repo.attempt_count(conn, event["event_id"]) + 1
                    await repo.insert_attempt(conn, user_id=event["user_id"], credential_id=event["credential_id"],
                                              event_id=event["event_id"], attempt_no=attempt_no, status_class=status)
        counts[status] += 1
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        counts["retry_pending"] += 1
        counts["retry_class:" + type(exc).__name__] += 1
        await _log_failure(event)
    return counts


async def _log_failure(event):
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                attempt_no = await repo.attempt_count(conn, event["event_id"]) + 1
                escalated = attempt_no >= MAX_ATTEMPTS
                await repo.insert_attempt(
                    conn, user_id=event["user_id"], credential_id=event["credential_id"], event_id=event["event_id"],
                    attempt_no=attempt_no, status_class="escalated" if escalated else "retry",
                    escalation_ref=uuid4() if escalated else None)
                if escalated:
                    # Automatic attempts are over: the position closes the retry loop and the
                    # projection shows activation_failed until an operator case resolves it.
                    await repo.insert_position(conn, "credential_" + event["event"], event["credential_id"], event["event_id"])
                    logger.warning("DPP P03 activation_escalated")
    except Exception as exc:
        logger.warning("DPP P03 attempt_log_failed class=%s", type(exc).__name__)


async def sweep_reviewed(counts):
    """(d) and (e): accounts in ``reviewed`` whose durable journals show re-activation or role end."""
    async with pool.connection() as conn:
        candidates = await repo.reviewed_candidates(conn)
    for candidate in candidates:
        try:
            async with pool.connection() as conn:
                async with conn.transaction():
                    user_id = str(candidate["user_id"])
                    await repo.lock(conn, [user_id])
                    since = candidate["occurred_at"]
                    role_end = await repo.role_end_event_after(conn, user_id, since)
                    reactivation = await repo.reactivation_event_after(conn, user_id, since)
                    if role_end is not None:
                        done = await try_activate(conn, user_id, cause="teacher_role_end", other_source_ref=role_end["id"])
                    elif reactivation is not None:
                        done = await try_activate(conn, user_id, cause="reactivation", other_source_ref=reactivation["id"])
                    else:
                        done = False
                    counts["sweep_activated" if done else "sweep_waiting"] += 1
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            counts["retry_pending"] += 1
            counts["retry_class:" + type(exc).__name__] += 1


async def sweep_active_rights(counts):
    async with pool.connection() as conn:
        candidates = await repo.active_candidates_missing_rights(conn)
    for candidate in candidates:
        try:
            async with pool.connection() as conn:
                async with conn.transaction():
                    user_id = str(candidate["user_id"])
                    await repo.lock(conn, [user_id])
                    end = await repo.status_end(conn, user_id)
                    if end is not None and end["to_status"] == "active":
                        counts["rights_saved"] += await save_rights(conn, user_id, end["id"])
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            counts["retry_pending"] += 1
            counts["retry_class:" + type(exc).__name__] += 1


async def run_once(*, batch_size=100):
    if not 1 <= batch_size <= 500:
        raise ValueError("invalid_consumer_bounds")
    counts = Counter()
    async with pool.connection() as conn:
        events = await repo.unprocessed_credential_events(conn, limit=batch_size)
    for event in events:
        await consume_event(event["event_id"], counts=counts)
    await sweep_reviewed(counts)
    await sweep_active_rights(counts)
    for code in sorted(c for c in counts if c.startswith("retry")):
        logger.warning("DPP P03 %s count=%d", code, counts[code])
    return dict(counts)


async def _loop(verification_mode):
    while not _stop.is_set():
        _wake.clear()
        if not verification_mode:
            try:
                await run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("DPP P03 discovery_retry_pending class=%s", type(exc).__name__)
        try:
            await asyncio.wait_for(_wake.wait(), timeout=SWEEP_SECONDS)
        except TimeoutError:
            pass


async def start_worker(*, verification_mode=False):
    global _task, _wake, _stop
    if _task is not None and not _task.done():
        return
    _wake = asyncio.Event()
    _stop = asyncio.Event()
    _task = asyncio.create_task(_loop(verification_mode), name="dpp-pro-activation-consumer")


async def stop_worker():
    global _task, _wake, _stop
    if _task is None:
        return
    _stop.set()
    _wake.set()
    _task.cancel()
    try:
        await _task
    except asyncio.CancelledError:
        pass
    _task = None
    _wake = None
    _stop = None
