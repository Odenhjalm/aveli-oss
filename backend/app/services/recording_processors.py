
from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from weakref import WeakSet


_taken = False
_told_to_stop: WeakSet[asyncio.Task[Any]] = WeakSet()


@contextmanager
def processors() -> Iterator[bool]:
    """Answer whether this step has the processors, and hold them if it does."""

    global _taken
    if _taken:
        yield False
        return
    _taken = True
    try:
        yield True
    finally:
        _taken = False


def tell_to_stop(worker: asyncio.Task[Any]) -> None:
    _told_to_stop.add(worker)
    worker.cancel()


def heed_stop() -> None:
    """Raise a stop that was asked for and lost on its way here.

    Only `tell_to_stop` counts.  Libraries cancel tasks too, for their own time
    limits, and must never end a worker.
    """

    if asyncio.current_task() in _told_to_stop:
        raise asyncio.CancelledError


__all__ = ["heed_stop", "processors", "tell_to_stop"]
