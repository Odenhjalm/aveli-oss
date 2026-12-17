"""Drain a local capture group without giving its clients lifecycle controls.

The harness owns the group, protects its inputs and captures the transport.
This fence covers cooperating clients on one event loop. It supplies neither
sender authority nor a durable record of consumption across restarts.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from weakref import ref

from .teacher_sender_catalog import TeacherSenderBlocked, TeacherSenderCatalog
from .teacher_sender_identity import RolloutControl, RolloutState


@dataclass(frozen=True, slots=True, repr=False)
class _Reader:
    hold: Callable[[], AbstractAsyncContextManager[RolloutState]]


class LocalCaptureRollout:

    def __init__(self) -> None:
        self._pid = os.getpid()
        self._loop = asyncio.get_running_loop()
        self._used_workers: set[str] = set()
        self._generation: object | None = None
        self._state: RolloutState | None = None
        self._holders = 0
        self._drained = asyncio.Event()
        self._drained.set()

    def _check_context(self, *, admission: bool = True) -> None:
        if os.getpid() != self._pid or asyncio.get_running_loop() is not self._loop:
            raise TeacherSenderBlocked("teacher_control_unavailable")
        if admission and (
            os.environ.get("APP_ENV") != "local"
            or os.environ.get("AVELI_BACKEND_TEST_PROCESS") != "1"
        ):
            raise TeacherSenderBlocked("teacher_control_unavailable")

    def publish(self, catalog: TeacherSenderCatalog, state: RolloutState) -> RolloutControl:
        """Install one complete, externally supplied test snapshot after drain."""
        self._check_context()
        if (
            self._generation is not None or self._holders
            or type(catalog) is not TeacherSenderCatalog or catalog.environment != "test"
            or type(state) is not RolloutState
            or type(state.expected_workers) is not frozenset or not state.expected_workers
            or any(type(w) is not str or not w.strip() for w in state.expected_workers)
            or self._used_workers.intersection(state.expected_workers)
            or not state.admits(catalog, next(iter(state.expected_workers)))
        ):
            raise TeacherSenderBlocked("teacher_rollout_blocked")
        self._used_workers.update(state.expected_workers)
        self._state = state
        generation = self._generation = object()
        lifecycle = ref(self)

        @asynccontextmanager
        async def hold() -> AsyncIterator[RolloutState]:
            owner = lifecycle()
            if owner is None:
                raise TeacherSenderBlocked("teacher_control_unavailable")
            owner._check_context()
            # No await between admission and registration, or during release.
            if generation is not owner._generation or owner._state is None:
                raise TeacherSenderBlocked("teacher_rollout_blocked")
            owner._holders += 1
            owner._drained.clear()
            try:
                yield owner._state
            finally:
                owner._holders -= 1
                if not owner._holders:
                    owner._drained.set()

        return _Reader(hold)

    async def retire(self) -> None:
        """Refuse new work immediately. Cancelling the wait never reopens admission."""
        self._check_context(admission=False)
        self._generation = None
        self._state = None
        await self._drained.wait()
