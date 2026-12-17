"""Private sender resolution at the provider handoff. No live authority is wired by default."""

from __future__ import annotations

import logging
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol
from uuid import UUID

from .teacher_sender_catalog import SenderGeneration, TeacherSenderBlocked, TeacherSenderCatalog


logger = logging.getLogger(__name__)

_SUPPORT = "support@example.invalid"
_TEACHER_SOURCES = frozenset({
    "gathering", "invitation", "referral", "student_import",
    "teacher_offer_campaign", "teacher_offer_preview",
})


@dataclass(frozen=True, slots=True, repr=False)
class TeacherMailSource:
    kind: str
    object_id: UUID
    intent_id: UUID  # Existing send/preview/invitation authority within the object.


@dataclass(frozen=True, slots=True, repr=False)
class OwnerEvidence:
    source: TeacherMailSource
    original_owner_id: UUID
    current_owner_ids: tuple[UUID, ...]
    authorized: bool
    role_subject_id: UUID
    role: str
    deletion_state: str
    tenure_id: UUID | None
    recipient: str  # Private canonical destination of this particular authorized intent.
    assignment_revision: int  # Authorized for this intent, distinct from the fleet revision.
    generation: SenderGeneration | None = None
    current_generation: SenderGeneration | None = None  # Read under the live entitlement fence.


class SourceAuthority(Protocol):
    def hold(self, source: TeacherMailSource) -> AbstractAsyncContextManager[OwnerEvidence]:
        ...


@dataclass(frozen=True, slots=True, repr=False)
class SupportAttestation:
    """Verified private evidence references issued by the independent rollout authority.

    The issuer binds all four receipts to the exact mailbox and withdraws the
    attestation under its fence when ownership, routing or monitoring changes.
    """

    address: str
    inbound_address: UUID | None
    external_receipt: UUID | None
    mailbox_owner: UUID | None
    monitoring: UUID | None
    verified_at: datetime
    valid_until: datetime

    def current(self, now: datetime) -> bool:
        refs = (self.inbound_address, self.external_receipt, self.mailbox_owner, self.monitoring)
        return (
            self.address == _SUPPORT
            and all(isinstance(ref, UUID) and ref.int != 0 for ref in refs)
            and isinstance(self.verified_at, datetime)
            and isinstance(self.valid_until, datetime)
            and isinstance(now, datetime)
            and self.verified_at.utcoffset() is not None
            and self.valid_until.utcoffset() is not None
            and now.utcoffset() is not None
            and self.verified_at <= now < self.valid_until
        )


@dataclass(frozen=True, slots=True, repr=False)
class WorkerAck:
    worker: str  # Unique process generation, not a reusable worker/host name.
    revision: int
    digest: str


@dataclass(frozen=True, slots=True, repr=False)
class RolloutState:
    environment: str
    revision: int
    digest: str
    open_for_handoff: bool
    expected_workers: frozenset[str]
    acknowledgements: tuple[WorkerAck, ...]
    support: SupportAttestation | None

    def admits(self, catalog: TeacherSenderCatalog, worker: str) -> bool:
        if (
            self.open_for_handoff is not True
            or self.environment != catalog.environment
            or type(self.revision) is not int
            or self.revision != catalog.revision
            or self.digest != catalog.digest
            or not isinstance(self.expected_workers, frozenset)
            or not isinstance(self.acknowledgements, tuple)
            or not worker
            or worker not in self.expected_workers
        ):
            return False
        seen = set()
        for ack in self.acknowledgements:
            if (
                type(ack) is not WorkerAck or not isinstance(ack.worker, str)
                or not ack.worker or ack.worker in seen
                or type(ack.revision) is not int or ack.revision != self.revision
                or ack.digest != self.digest
            ):
                return False
            seen.add(ack.worker)
        return seen == self.expected_workers


class RolloutControl(Protocol):
    def hold(self) -> AbstractAsyncContextManager[RolloutState]:
        """Read under the shared admission fence, retained through provider handoff.

        The authority is independent of the worker's catalog cache. An operator
        closes admission, drains in-flight holders, installs a new revision and
        requires every expected instance generation to acknowledge it before
        reopening. Invalidating support or removing a process uses the same fence.
        """
        ...


@dataclass(frozen=True, slots=True, repr=False)
class _TeacherSender:
    from_header: str
    reply_to: str
    _support: SupportAttestation
    _now: Callable[[], datetime]

    def ensure_current(self) -> None:
        # Worker-pool contention can delay I/O after the async checks.
        try:
            current = self._support.current(self._now())
        except Exception:
            current = False
        if not current:
            raise TeacherSenderBlocked("teacher_support_unverified")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _same_destination(recipient: str, approved: str) -> bool:
    if not isinstance(recipient, str) or not isinstance(approved, str):
        return False
    local, separator, domain = recipient.strip().rpartition("@")
    approved_local, _, approved_domain = approved.strip().rpartition("@")
    # ASCII DNS labels are case-insensitive. Unicode case folding can collapse
    # distinct internationalized domains, so compare those labels exactly.
    same_domain = domain == approved_domain or (
        domain.isascii() and approved_domain.isascii() and domain.lower() == approved_domain.lower()
    )
    return bool(separator and local and domain and local == approved_local and same_domain)


class TeacherSenderResolver:
    def __init__(
        self, *, catalog: TeacherSenderCatalog, worker: str,
        control: RolloutControl | None = None, ownership: SourceAuthority | None = None,
        now: Callable[[], datetime] = _utcnow,
    ) -> None:
        if type(catalog) is not TeacherSenderCatalog:
            raise TeacherSenderBlocked("sender_catalog_invalid")
        self._catalog = catalog
        self._worker = worker
        self._control = control
        self._ownership = ownership
        self._now = now

    @asynccontextmanager
    async def handoff(self, source: TeacherMailSource, *, recipient: str) -> AsyncIterator[_TeacherSender]:
        if (
            not isinstance(source, TeacherMailSource)
            or not isinstance(source.kind, str) or source.kind not in _TEACHER_SOURCES
            or not isinstance(source.object_id, UUID) or not source.object_id.int
            or not isinstance(source.intent_id, UUID) or not source.intent_id.int
        ):
            raise TeacherSenderBlocked("teacher_source_unauthorized")
        if self._control is None or self._ownership is None:
            raise TeacherSenderBlocked("teacher_control_unavailable")

        # Keep BOTH leases until the transport finishes. Never expose a cached
        # sender as a capability that a later send can redeem outside the fence.
        stack = AsyncExitStack()
        issued = False
        try:
            try:
                state = await stack.enter_async_context(self._control.hold())
                if type(state) is not RolloutState or not state.admits(self._catalog, self._worker):
                    raise TeacherSenderBlocked("teacher_rollout_blocked")
                evidence = await stack.enter_async_context(self._ownership.hold(source))
                if (
                    type(evidence) is not OwnerEvidence or evidence.source != source
                    or not _same_destination(recipient, evidence.recipient)
                    or evidence.authorized is not True
                    or not isinstance(evidence.original_owner_id, UUID)
                    or evidence.current_owner_ids != (evidence.original_owner_id,)
                    or evidence.role_subject_id != evidence.original_owner_id
                ):
                    raise TeacherSenderBlocked("teacher_source_unauthorized")
                if evidence.role != "teacher" or evidence.deletion_state != "active":
                    raise TeacherSenderBlocked("teacher_role_inactive")
                assignment = self._catalog.assignment_for(evidence.original_owner_id)
                if (assignment.tenure_id is not None or evidence.tenure_id is not None
                        or type(assignment.generation) is not SenderGeneration
                        or type(evidence.generation) is not SenderGeneration
                        or type(evidence.current_generation) is not SenderGeneration
                        or evidence.generation != assignment.generation
                        or evidence.current_generation != assignment.generation
                        or type(evidence.assignment_revision) is not int
                        or evidence.assignment_revision != assignment.revision):
                    raise TeacherSenderBlocked("teacher_assignment_changed")
                if type(state.support) is not SupportAttestation:
                    raise TeacherSenderBlocked("teacher_support_unverified")
                sender = _TeacherSender(assignment.from_header, _SUPPORT, state.support, self._now)
                sender.ensure_current()
            except TeacherSenderBlocked:
                raise
            except Exception:
                # A reader's exception may contain a private query, token or subject.
                sender = None
            if sender is None:
                raise TeacherSenderBlocked("teacher_authority_unavailable")
            issued = True
            yield sender
        finally:
            # Let transactional readers observe a failed/cancelled body. A
            # release error must not replace its already known refusal or outcome.
            failure = sys.exc_info()
            try:
                await stack.__aexit__(*failure)
            except Exception:
                logger.warning("Teacher sender authority release failed")
                if failure[1] is None:
                    reason = "teacher_handoff_uncertain" if issued else "teacher_authority_unavailable"
                    raise TeacherSenderBlocked(reason) from None
