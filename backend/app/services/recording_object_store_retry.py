
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import aclosing, contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
import logging
from pathlib import Path
import time
from typing import Any, TypeVar

from .recording_source_object_storage import (
    ListedObject,
    ObjectBody,
    ObjectHead,
    RecordingSourceObjectStorageError,
    StoredObject,
)


logger = logging.getLogger(__name__)

# How often a worker tries the same work by itself.
AUTOMATIC_TRIES = 3
# Ten minutes, then an hour.  Three failures therefore span at least seventy
# minutes plus the work between them.
TRANSIENT_RETRY_GROWTH = 6
MAX_TRANSIENT_RETRY_SECONDS = 3600
# Asked while the claim is still uncommitted, so it must stay well inside the
# database's fifteen-second limit for an idle transaction.
STORAGE_QUESTION_TIMEOUT_SECONDS = 8.0
# A store that stays silent holds every waiting lesson, so it is reported as an
# error after ten minutes and then once an hour until it answers.
STORAGE_SILENCE_ALARM_SECONDS = 600.0
STORAGE_SILENCE_REPEAT_SECONDS = 3600.0
# Together a hundred seconds: longer than a dropped connection or a restarting
# gateway, far shorter than the work a new attempt would redo.
REPEAT_WAITS_SECONDS = (1.0, 3.0, 9.0, 27.0, 60.0)
# What repeating one operation may cost: the waits, and in every repeat the time
# since it last brought a new byte.  Without it a store that accepts connections
# and then hangs could take its whole read timeout six times.  The first try is
# not counted: a long upload that breaks late is worth as many repeats as any.
REPEAT_WINDOW_SECONDS = 180.0

_Result = TypeVar("_Result")
_waits_end_at: ContextVar[float | None] = ContextVar(
    "recording_storage_waits_end_at", default=None
)


def transient_retry_at(first_wait_seconds: int, *, failures: int) -> datetime:
    """When the next try may start, after this many that failed transiently."""

    seconds = min(
        MAX_TRANSIENT_RETRY_SECONDS,
        max(1, first_wait_seconds) * TRANSIENT_RETRY_GROWTH ** max(0, failures - 1),
    )
    return datetime.now(UTC) + timedelta(seconds=seconds)


async def store_answers(store: Any, object_key: str) -> bool:
    """Whether the store responds at all, learned from one cheap request.

    An absence is an answer, and so is a refusal.  Only a transient failure
    means that work started now would be spent on nothing.
    """

    try:
        async with asyncio.timeout(STORAGE_QUESTION_TIMEOUT_SECONDS):
            await store.head_object(object_key)
    except TimeoutError:
        return False
    except RecordingSourceObjectStorageError as failure:
        return failure.outcome != "retryable"
    return True


class StorageSilence:
    """Say when the store falls silent, and say it louder if it stays so."""

    def __init__(self, step: str) -> None:
        self._step = step
        self._since: float | None = None
        self._next_alarm = 0.0

    def observe(self, answers: bool, *, now: float) -> None:
        if answers:
            if self._since is not None:
                self._say(logging.WARNING, "AVAILABLE", now)
                self._since = None
        elif self._since is None:
            self._since = now
            self._next_alarm = now + STORAGE_SILENCE_ALARM_SECONDS
            self._say(logging.WARNING, "UNAVAILABLE", now)
        elif now >= self._next_alarm:
            self._next_alarm = now + STORAGE_SILENCE_REPEAT_SECONDS
            self._say(logging.ERROR, "SILENT", now)

    def _say(self, level: int, state: str, now: float) -> None:
        since = now if self._since is None else self._since
        logger.log(
            level,
            f"RECORDING_STORAGE_{state}",
            extra={
                "recording_storage": {
                    "step": self._step,
                    "silent_seconds": round(now - since),
                    "protected_detail_logged": False,
                }
            },
        )


@contextmanager
def storage_waits_end_at(moment: float) -> Iterator[None]:
    """Let no storage operation inside wait past ``moment`` on ``time.monotonic``.

    A claim that runs out while storage is failing is an expired claim, and an
    expired claim is unknown execution.  Giving up in time keeps the failure
    what it is: known and transient.
    """

    token = _waits_end_at.set(moment)
    try:
        yield
    finally:
        _waits_end_at.reset(token)


class RetryingRecordingObjectStore:
    """The store surface both steps use, with transient failures waited out."""

    def __init__(
        self,
        store: Any,
        *,
        waits: tuple[float, ...] = REPEAT_WAITS_SECONDS,
        window_seconds: float = REPEAT_WINDOW_SECONDS,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._store = store
        self._waits = waits
        self._window_seconds = window_seconds
        self._sleep = sleep
        self._clock = clock

    @property
    def bucket(self) -> str:
        return self._store.bucket

    async def head_object(self, object_key: str) -> ObjectHead:
        return await self._repeat("head", lambda: self._store.head_object(object_key))

    async def get_object_bytes(
        self,
        object_key: str,
        *,
        byte_range: tuple[int, int] | None = None,
    ) -> ObjectBody:
        return await self._repeat(
            "get",
            lambda: self._store.get_object_bytes(object_key, byte_range=byte_range),
        )

    async def put_object(
        self,
        object_key: str,
        *,
        source_path: Path,
        content_type: str,
    ) -> StoredObject:
        return await self._repeat(
            "put",
            lambda: self._store.put_object(
                object_key, source_path=source_path, content_type=content_type
            ),
        )

    async def list_prefix(self, prefix: str) -> tuple[ListedObject, ...]:
        return await self._repeat("list", lambda: self._store.list_prefix(prefix))

    async def delete_object(self, object_key: str) -> None:
        await self._store.delete_object(object_key)

    async def iter_object(self, object_key: str) -> AsyncIterator[bytes]:
        """The object's bytes exactly once, even when the stream has to restart.

        A broken stream is read again from the start and what was already
        handed out is dropped.  A byte range would be cheaper, but the gateway
        compresses text bodies, so an offset counted here need not be the
        offset the gateway would resume from.
        """

        repeats = _Repeats(self, "stream")
        delivered = 0
        while True:
            position = 0
            try:
                async with aclosing(self._store.iter_object(object_key)) as stream:
                    async for chunk in stream:
                        position += len(chunk)
                        unseen = position - delivered
                        if unseen <= 0:
                            continue
                        delivered = position
                        repeats.moved_forward()
                        yield chunk[-unseen:]
                if position < delivered:
                    # The object is shorter now than it was a moment ago.
                    raise RecordingSourceObjectStorageError(
                        "reconciliation_required",
                        "recording_media_object_storage_stream_inconsistent",
                    )
                return
            except RecordingSourceObjectStorageError as failure:
                if not await repeats.wait_after(failure):
                    raise

    async def _repeat(
        self, operation: str, call: Callable[[], Awaitable[_Result]]
    ) -> _Result:
        repeats = _Repeats(self, operation)
        while True:
            try:
                return await call()
            except RecordingSourceObjectStorageError as failure:
                if not await repeats.wait_after(failure):
                    raise


class _Repeats:
    """What one operation may still wait."""

    def __init__(self, owner: RetryingRecordingObjectStore, operation: str) -> None:
        self._owner = owner
        self._operation = operation
        self._used = 0
        self._cost_seconds = 0.0
        self._last_moved_at = owner._clock()

    def moved_forward(self) -> None:
        """A new byte arrived, so the time until now was not wasted."""

        self._last_moved_at = self._owner._clock()

    async def wait_after(self, failure: RecordingSourceObjectStorageError) -> bool:
        """Wait and answer True, or answer False when the failure must stand."""

        owner = self._owner
        if failure.outcome != "retryable" or self._used >= len(owner._waits):
            return False
        now = owner._clock()
        if self._used:
            self._cost_seconds += now - self._last_moved_at
        wait = owner._waits[self._used]
        if self._cost_seconds + wait > owner._window_seconds:
            return False
        ends_at = _waits_end_at.get()
        if ends_at is not None and now + wait >= ends_at:
            return False
        self._used += 1
        logger.warning(
            "RECORDING_STORAGE_OPERATION_REPEATED",
            extra={
                "recording_storage": {
                    "operation": self._operation,
                    "repeat": self._used,
                    "wait_seconds": wait,
                    "cause": _cause(failure),
                    "protected_detail_logged": False,
                }
            },
        )
        await owner._sleep(wait)
        self._cost_seconds += wait
        self._last_moved_at = owner._clock()
        return True


def _cause(failure: RecordingSourceObjectStorageError) -> str:
    """The transport's exception class, or that the store itself answered so."""

    cause = failure.__cause__
    return "store_response" if cause is None else type(cause).__name__


__all__ = [
    "AUTOMATIC_TRIES",
    "REPEAT_WAITS_SECONDS",
    "REPEAT_WINDOW_SECONDS",
    "RetryingRecordingObjectStore",
    "StorageSilence",
    "storage_waits_end_at",
    "store_answers",
    "transient_retry_at",
]
