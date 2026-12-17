"""Synthetic private histories and captured handoffs. No issuance or durable state."""

import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest

from app.services import email_service
from app.services.teacher_sender_catalog import (
    PROSPECTIVE_FORMAT, CatalogAuthority, SenderGeneration, TeacherSenderBlocked,
    TeacherSenderCatalog, change_digest,
)
from app.services.teacher_sender_identity import (
    OwnerEvidence, RolloutState, SupportAttestation, TeacherMailSource, TeacherSenderResolver,
    WorkerAck,
)

OPERATOR = UUID(int=10)
RECIPIENT = "synthetic@example.test"
NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)


def append(history, teacher, status, *, generation=None, revision=1, **updates):
    row = {
        "revision": len(history) + 1,
        "previous": change_digest("test", history[-1], format=PROSPECTIVE_FORMAT) if history else None,
        "subject_id": str(UUID(int=teacher)), "operator_id": str(OPERATOR),
        "approval_id": str(UUID(int=100 + len(history))), "status": status,
        "generation": str(UUID(int=generation or 20 + teacher)), "assignment_revision": revision,
        "address": f"prov-{teacher}@example.invalid", "display_name": "Åsa",
        **updates,
    }
    return [*history, row]


def active(history, teacher, **updates):
    history = append(history, teacher, "pending", **updates)
    return append(history, teacher, "active", **updates)


def authority(history, version=PROSPECTIVE_FORMAT):
    pins = tuple(change_digest("test", row, format=version) for row in history)
    return CatalogAuthority(
        "test", pins, frozenset({OPERATOR}),
        {UUID(row["approval_id"]): pin for row, pin in zip(history, pins, strict=True)},
        frozenset(), format=version,
    )


def load(history, trusted=None, version=PROSPECTIVE_FORMAT):
    data = {"environment": "test", "revisions": history}
    if version is not None:
        data["format"] = version
    return TeacherSenderCatalog.load(
        json.dumps(data), environment="test", authority=trusted or authority(history, version),
    )


def evidence(teacher=1):
    source = TeacherMailSource("referral", UUID(int=30 + teacher), UUID(int=40 + teacher))
    owner = UUID(int=teacher)
    generation = SenderGeneration(UUID(int=20 + teacher))
    return OwnerEvidence(source, owner, (owner,), True, owner, "teacher", "active", None,
                         RECIPIENT, 1, generation, generation)


class Lease:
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
def transport(monkeypatch):
    captured = []

    async def allowed(recipient, *, conn):
        return False

    monkeypatch.setattr(email_service.settings, "resend_api_key", "test")
    monkeypatch.setattr(email_service.resend, "api_key", None)
    monkeypatch.setattr(email_service.email_opt_out, "is_suppressed", allowed)
    monkeypatch.setattr(email_service.email_opt_out, "unsubscribe_url", lambda _: "https://example.test/av")

    def send(catalog, facts):
        support = SupportAttestation("support@example.invalid", *(UUID(int=i) for i in range(50, 54)),
                                     NOW, NOW + timedelta(hours=1))
        ack = WorkerAck("worker:1", catalog.revision, catalog.digest)
        control = Lease(RolloutState("test", catalog.revision, catalog.digest, True,
                                     frozenset({ack.worker}), (ack,), support))
        owner = Lease(facts)
        resolver = TeacherSenderResolver(catalog=catalog, worker=ack.worker, control=control,
                                         ownership=owner, now=lambda: NOW)

        def capture(payload, *, options):
            number = facts.original_owner_id.int
            captured.append(control.held and owner.held
                            and payload["from"] == f"Åsa på Aveli <prov-{number}@example.invalid>"
                            and payload["reply_to"] == "support@example.invalid")
            return {"id": "test-message"}

        monkeypatch.setattr(email_service.resend.Emails, "send", capture)
        asyncio.run(email_service.send_teacher_email(
            source=facts.source, resolver=resolver, to_email=RECIPIENT,
            subject="Hälsning", text_body="Hej",
        ))

    return send, captured


def test_b01_active_incumbent_without_tenure_and_new_teacher_have_individual_revision_one(transport):
    send, captured = transport
    first = active([], 1)
    both = active(first, 2)
    unchanged = evidence()
    send(load(first), unchanged)
    catalog = load(both)
    assert catalog.revision == 4
    for teacher in (1, 2):
        assignment = catalog.assignment_for(UUID(int=teacher))
        assert assignment.revision == 1
        assert assignment.tenure_id is None
        assert type(assignment.generation) is SenderGeneration
    send(catalog, unchanged)
    send(catalog, evidence(2))
    send(load(append(both, 2, "retired")), unchanged)
    assert captured == [True] * 4


@pytest.mark.parametrize("changes", [
    {"generation": None}, {"current_generation": None},
    {"generation": UUID(int=21)}, {"current_generation": UUID(int=21)},
    {"generation": SenderGeneration(UUID(int=22))}, {"current_generation": SenderGeneration(UUID(int=22))},
    {"assignment_revision": 2}, {"assignment_revision": True},
    {"tenure_id": UUID(int=21)}, {"role": "learner"}, {"deletion_state": "pending"},
    {"tenure_id": UUID(int=21), "generation": None, "current_generation": None},
])
def test_missing_stale_untyped_or_mixed_authority_never_reaches_transport(transport, changes):
    send, captured = transport
    with pytest.raises(TeacherSenderBlocked):
        send(load(active([], 1)), replace(evidence(), **changes))
    assert not captured


def test_formats_and_authorities_are_not_interchangeable(transport):
    send, captured = transport
    history = active([], 1)
    trusted = authority(history)
    for invalid in (
        replace(trusted, format=None), replace(trusted, approved_changes={}),
        replace(trusted, authorized_operators=frozenset()),
        replace(authority(history, None), format=PROSPECTIVE_FORMAT),
    ):
        with pytest.raises(TeacherSenderBlocked):
            load(history, invalid)
    for row in history:
        row["tenure_id"] = row.pop("generation")
        del row["assignment_revision"]
    history[1]["previous"] = change_digest("test", history[0])
    with pytest.raises(TeacherSenderBlocked):
        load(history)
    legacy = load(history, version=None)
    historical = legacy.assignment_for(UUID(int=1))
    assert historical.revision == 2
    assert historical.generation is None
    mixed = replace(evidence(), tenure_id=UUID(int=21), assignment_revision=2)
    for facts in (replace(mixed, generation=None, current_generation=None), mixed,
                  replace(mixed, tenure_id=None)):
        with pytest.raises(TeacherSenderBlocked, match="teacher_assignment_changed"):
            send(legacy, facts)
    assert not captured


@pytest.mark.parametrize("status", ["inactive", "retired"])
def test_closed_generation_cannot_be_activated_or_registered_again(transport, status):
    send, captured = transport
    history = append(active([], 1), 1, status)
    with pytest.raises(TeacherSenderBlocked, match="sender_assignment_inactive"):
        send(load(history), evidence())
    for bad in (
        append(history, 1, "active"),
        append(history, 1, "pending", revision=2, address="annan@example.invalid"),
        append(history, 2, "pending", generation=21),
        append(history, 2, "pending", address="PROV-1@example.invalid"),
    ):
        with pytest.raises(TeacherSenderBlocked):
            load(bad)
    assert not captured


def test_new_individual_revision_cannot_rebind_an_old_source(transport):
    send, captured = transport
    next_generation = SenderGeneration(UUID(int=23))
    catalog = load(active(active([], 1), 1, revision=2, generation=23))
    changed = replace(evidence(), current_generation=next_generation)
    for stale in (changed, replace(changed, assignment_revision=2), replace(changed, generation=next_generation)):
        with pytest.raises(TeacherSenderBlocked):
            send(catalog, stale)
    assert not captured
    fresh = replace(changed, source=replace(changed.source, intent_id=UUID(int=70)),
                    assignment_revision=2, generation=next_generation)
    send(catalog, fresh)
    assert captured == [True]


def test_approval_is_specific_to_one_registration_and_immutable_until_activation():
    pending = append([], 1, "pending")
    for bad in (
        append([], 1, "active"), append([], 1, "pending", revision=True),
        append([], 1, "pending", revision=2), append([], 1, "pending", tenure_id=str(UUID(int=21))),
        append(pending, 1, "active", display_name="Ann"), append(pending, 1, "active", generation=22),
        append(pending, 1, "active", revision=2), append(pending, 1, "active", operator_id=str(UUID(int=1))),
    ):
        with pytest.raises(TeacherSenderBlocked):
            load(bad)
    for invalid in (UUID(int=0), str(UUID(int=21)), 21):
        with pytest.raises(TeacherSenderBlocked):
            SenderGeneration(invalid)


@pytest.mark.parametrize("field", ["assignment_revision", "generation", "tenure_id"])
def test_overflow_is_rejected_before_hashing_private_input(field):
    history = active([], 1)
    version = PROSPECTIVE_FORMAT
    if field == "tenure_id":
        version = None
        for row in history:
            row["tenure_id"] = row.pop("generation")
            del row["assignment_revision"]
    trusted = authority(history, version)
    history[0][field] = float("inf")
    with pytest.raises(TeacherSenderBlocked):
        load(history, trusted, version)
