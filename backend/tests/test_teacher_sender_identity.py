"""Isolated authority tests, including competing generations in separate processes."""

import asyncio
import json
import multiprocessing
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest

from app.services.teacher_sender_catalog import (
    PROSPECTIVE_FORMAT, CatalogAuthority, SenderGeneration, TeacherSenderBlocked,
    TeacherSenderCatalog, change_digest,
)
from app.services.teacher_sender_identity import (
    OwnerEvidence, RolloutState, SupportAttestation, TeacherMailSource,
    TeacherSenderResolver, WorkerAck,
)


DESTINATION = "authorized@example.test"


class FixedLease:
    def __init__(self, value):
        self.value = value
        self.held = False

    @asynccontextmanager
    async def hold(self, *args):
        self.held = True
        try:
            yield self.value
        finally:
            self.held = False


@pytest.fixture
def world():
    environment = "fixture"
    source = TeacherMailSource("gathering", uuid4(), uuid4())
    subject, generation, operator = uuid4(), SenderGeneration(uuid4()), uuid4()
    history, pins, approvals = [], [], {}
    for status in ("pending", "active"):
        approval = uuid4()
        change = {
            "subject_id": str(subject), "generation": str(generation.value), "assignment_revision": 1,
            "operator_id": str(operator), "approval_id": str(approval),
            "address": "testpedagog@example.invalid", "display_name": "Åsa", "status": status,
            "revision": len(history) + 1, "previous": pins[-1] if pins else None,
        }
        pin = change_digest(environment, change, format=PROSPECTIVE_FORMAT)
        history.append(change)
        pins.append(pin)
        approvals[approval] = pin
    catalog = TeacherSenderCatalog.load(
        json.dumps({"format": PROSPECTIVE_FORMAT, "environment": environment, "revisions": history}),
        environment=environment,
        authority=CatalogAuthority(environment, tuple(pins), frozenset({operator}), approvals,
                                   frozenset(), format=PROSPECTIVE_FORMAT),
    )
    now = datetime(2026, 12, 13, tzinfo=timezone.utc)
    support = SupportAttestation("support@example.invalid", uuid4(), uuid4(), uuid4(), uuid4(),
                                 now - timedelta(hours=1), now + timedelta(hours=1))
    workers = frozenset({"a:1", "b:2"})
    acks = tuple(WorkerAck(w, catalog.revision, catalog.digest) for w in sorted(workers))
    control = FixedLease(RolloutState(environment, catalog.revision, catalog.digest, True,
                                     workers, acks, support))
    ownership = FixedLease(OwnerEvidence(source, subject, (subject,), True, subject,
                                        "teacher", "active", None, DESTINATION, 1, generation, generation))
    resolver = TeacherSenderResolver(catalog=catalog, worker="a:1", control=control,
                                     ownership=ownership, now=lambda: now)
    return source, catalog, control, ownership, resolver, now


def denied(source, resolver, reason):
    async def attempt():
        with pytest.raises(TeacherSenderBlocked) as exc:
            async with resolver.handoff(source, recipient=DESTINATION):
                pytest.fail("unexpected admission")
        assert exc.value.reason == reason
    asyncio.run(attempt())


@pytest.mark.parametrize("change", ["closed", "wrong_environment", "wrong_revision", "different_bytes",
                                    "new_process", "missing_peer", "extra_peer", "duplicate_peer",
                                    "unacknowledged_bytes", "unacknowledged_revision"])
def test_a15_revision_and_exact_process_generations(world, change):
    source, _, control, owner, resolver, _ = world
    state = control.value
    first, second = state.acknowledgements
    changes = {
        "closed": {"open_for_handoff": False},
        "wrong_environment": {"environment": "other"},
        "wrong_revision": {"revision": state.revision - 1},
        "different_bytes": {"digest": "9" * 64},
        "new_process": {"expected_workers": frozenset({"a:3", "b:2"})},
        "missing_peer": {"acknowledgements": (first,)},
        "extra_peer": {"acknowledgements": (first, second, replace(first, worker="c:1"))},
        "duplicate_peer": {"acknowledgements": (first, first, second)},
        "unacknowledged_bytes": {"acknowledgements": (first, replace(second, digest="9" * 64))},
        "unacknowledged_revision": {"acknowledgements": (first, replace(second, revision=1))},
    }
    control.value = replace(state, **changes[change])
    denied(source, resolver, "teacher_rollout_blocked")
    assert not control.held and not owner.held


@pytest.mark.parametrize("fact", ["inbound_address", "external_receipt", "mailbox_owner", "monitoring",
                                 "wrong_address", "expired", "future", "no_time_zone", "nul_ref"])
def test_a09_each_support_condition_at_final_authorization(world, fact):
    source, _, control, _, resolver, now = world
    update = {
        "wrong_address": {"address": "info@example.invalid"}, "expired": {"valid_until": now},
        "future": {"verified_at": now + timedelta(seconds=1)},
        "no_time_zone": {"valid_until": now.replace(tzinfo=None)},
        "nul_ref": {"mailbox_owner": UUID(int=0)},
    }.get(fact, {fact: None})
    control.value = replace(control.value, support=replace(control.value.support, **update))
    denied(source, resolver, "teacher_support_unverified")


def test_a06_a21_unavailable_authority_fails_closed_with_safe_diagnostic(world):
    source, catalog, control, _, _, _ = world
    denied(source, TeacherSenderResolver(catalog=catalog, worker="a:1"), "teacher_control_unavailable")

    class Unavailable:
        @asynccontextmanager
        async def hold(self, source):
            raise OSError("private reader diagnostics")
            yield  # pragma: no cover

    resolver = TeacherSenderResolver(catalog=catalog, worker="a:1", control=control, ownership=Unavailable())
    denied(source, resolver, "teacher_authority_unavailable")
    assert not control.held


@pytest.mark.parametrize("kind", ["ordinary", "account_security", "organization_campaign", ""])
def test_a11_organizational_purpose_cannot_enter_teacher_boundary(world, kind):
    source, _, _, _, resolver, _ = world
    denied(replace(source, kind=kind), resolver, "teacher_source_unauthorized")


def _close_after_drain(lock, opened, channel):
    # Independent operator process. Do not mark the cutover complete until
    # every handoff that won admission before it has left the shared fence.
    acquired = lock.acquire(False)
    if acquired:
        lock.release()
    channel.send(acquired)
    with lock:
        opened.value = False
    channel.send("closed")
    channel.close()


def test_a15_independent_process_cutoff_and_already_admitted_handoff(world):
    source, catalog, snapshot, ownership, _, now = world
    ctx = multiprocessing.get_context("spawn")
    lock, opened = ctx.Lock(), ctx.RawValue("b", True)
    receiver, sender = ctx.Pipe(duplex=False)

    class SharedControl:
        @asynccontextmanager
        async def hold(self):
            with lock:
                yield replace(snapshot.value, open_for_handoff=bool(opened.value))

    control = SharedControl()
    workers = [TeacherSenderResolver(catalog=catalog, worker=name, control=control,
                                     ownership=ownership, now=lambda: now)
               for name in sorted(snapshot.value.expected_workers)]
    operator = ctx.Process(target=_close_after_drain, args=(lock, opened, sender))
    try:
        async def earlier_handoff():
            async with workers[0].handoff(source, recipient=DESTINATION) as identity:
                operator.start()
                assert await asyncio.to_thread(receiver.poll, 15)
                assert receiver.recv() is False
                assert ownership.held
                assert identity.from_header == "Åsa på Aveli <testpedagog@example.invalid>"
        asyncio.run(earlier_handoff())
        assert receiver.poll(15)
        assert receiver.recv() == "closed"
        operator.join(15)
        assert operator.exitcode == 0
        for worker in workers:
            denied(source, worker, "teacher_rollout_blocked")
    finally:
        if operator.pid is not None and operator.is_alive():
            operator.terminate()
            operator.join(5)
        receiver.close()
        sender.close()


@pytest.mark.parametrize("kind", ["gathering", "invitation", "referral", "student_import",
                                  "teacher_offer_campaign", "teacher_offer_preview"])
def test_a04_only_the_exact_source_and_intent_can_use_the_grant(world, kind):
    source, _, _, ownership, resolver, _ = world
    source = replace(source, kind=kind)
    ownership.value = replace(ownership.value, source=source)
    async def current():
        async with resolver.handoff(source, recipient="authorized@EXAMPLE.TEST") as sender:
            assert sender.reply_to == "support@example.invalid"
    asyncio.run(current())
    denied(replace(source, intent_id=uuid4()), resolver, "teacher_source_unauthorized")
    denied(replace(source, object_id=uuid4()), resolver, "teacher_source_unauthorized")


@pytest.mark.parametrize("change,reason", [
    ("ambiguous", "teacher_source_unauthorized"), ("gone", "teacher_source_unauthorized"),
    ("substituted_subject", "teacher_source_unauthorized"), ("deleted", "teacher_role_inactive"),
    ("missing_generation", "teacher_assignment_changed"), ("learner", "teacher_role_inactive"),
])
def test_a04_a06_exactly_one_existing_owner_and_uninterrupted_right(world, change, reason):
    source, _, _, owner, resolver, _ = world
    evidence = owner.value
    updates = {
        "ambiguous": {"current_owner_ids": (evidence.original_owner_id, uuid4())},
        "gone": {"current_owner_ids": ()},
        "substituted_subject": {"role_subject_id": uuid4()},
        "deleted": {"deletion_state": "pending"}, "missing_generation": {"generation": None},
        "learner": {"role": "learner"},
    }
    owner.value = replace(evidence, **updates[change])
    denied(source, resolver, reason)


def test_a21_reader_release_observes_and_preserves_known_refusal(world, caplog):
    source, catalog, control, owner, _, now = world
    observed = []

    class Reader:
        @asynccontextmanager
        async def hold(self, source):
            try:
                yield owner.value
            except TeacherSenderBlocked as exc:
                observed.append(exc.reason)
                raise OSError("private reader failure")

    resolver = TeacherSenderResolver(catalog=catalog, worker="a:1", control=control, ownership=Reader(),
                                     now=lambda: now)
    control.value = replace(control.value, support=None)
    denied(source, resolver, "teacher_support_unverified")
    assert observed == ["teacher_support_unverified"]
    assert not control.held
    assert "private reader failure" not in caplog.text


def test_a04_distinct_international_domains_cannot_share_a_recipient_grant(world):
    source, _, _, owner, resolver, _ = world
    owner.value = replace(owner.value, recipient="authorized@faß.example")
    async def attempt():
        with pytest.raises(TeacherSenderBlocked) as exc:
            async with resolver.handoff(source, recipient="authorized@fass.example"):
                pytest.fail("unexpected admission for a different destination")
        assert exc.value.reason == "teacher_source_unauthorized"
    asyncio.run(attempt())
