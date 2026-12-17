
import asyncio
import logging
import time
from datetime import datetime, timezone

from ..db import pool
from ..repositories import connect as repo

logger = logging.getLogger(__name__)
THROTTLE_SECONDS = 300
NO_BINDING_RECHECK_SECONDS = 60
_last_written: dict[str, float] = {}
_no_binding_seen: dict[str, float] = {}
_pending: set[str] = set()
_tasks: set = set()
_MAX_TRACKED = 50_000


def _due(user_id: str, now: float) -> bool:
    last = _last_written.get(user_id)
    if last is not None and now - last < THROTTLE_SECONDS:
        return False
    seen = _no_binding_seen.get(user_id)
    return seen is None or now - seen >= NO_BINDING_RECHECK_SECONDS


async def record_visit(user_id) -> bool:
    user_id = str(user_id)
    now = time.monotonic()
    if not _due(user_id, now):
        return False
    if len(_last_written) + len(_no_binding_seen) >= _MAX_TRACKED:
        _last_written.clear()
        _no_binding_seen.clear()
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                if not await repo.has_open_binding(conn, user_id):
                    _no_binding_seen[user_id] = now
                    return False
                await repo.record_activity(conn, user_id, datetime.now(timezone.utc))
        _last_written[user_id] = now
        _no_binding_seen.pop(user_id, None)
        return True
    except Exception as exc:
        logger.debug("DPP P04 activity_write_skipped class=%s", type(exc).__name__)
        return False


def note_visit(user_id) -> bool:
    """Note a logged-in visit off the request path: the write runs as its own task so it
    never waits for the pool or the subject lock inside a request (C5A-A14: never a
    reason to refuse or delay). Returns whether a write task was started."""
    user_id = str(user_id)
    if user_id in _pending or not _due(user_id, time.monotonic()):
        return False
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    _pending.add(user_id)
    task = loop.create_task(record_visit(user_id))
    _tasks.add(task)

    def _done(finished, user_id=user_id):
        _tasks.discard(finished)
        _pending.discard(user_id)

    task.add_done_callback(_done)
    return True


def reset_throttle() -> None:
    _last_written.clear()
    _no_binding_seen.clear()
    _pending.clear()
