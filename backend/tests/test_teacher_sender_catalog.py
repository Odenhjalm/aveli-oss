import hashlib
import json
from dataclasses import replace
from uuid import UUID

import pytest

from app.services.teacher_sender_catalog import (
    CatalogAuthority,
    TeacherSenderBlocked,
    TeacherSenderCatalog,
    change_digest,
)
from app.services.teacher_sender_identity import RolloutState, WorkerAck


ENVIRONMENT = "test"
SUBJECT = UUID(int=1)
TENURE = UUID(int=2)
OPERATOR = UUID(int=3)


def append_change(changes, *, status, **updates):
    revision = len(changes) + 1
    change = {
        "revision": revision,
        "previous": change_digest(ENVIRONMENT, changes[-1]) if changes else None,
        "subject_id": str(SUBJECT),
        "tenure_id": str(TENURE),
        "operator_id": str(OPERATOR),
        "approval_id": str(UUID(int=100 + revision)),
        "status": status,
        "address": "syntetisk-larare@example.invalid",
        "display_name": "Åsa-Linn",
        **updates,
    }
    return [*changes, change]


def active_history():
    return append_change(append_change([], status="pending"), status="active")


def encode(changes):
    return json.dumps({"environment": ENVIRONMENT, "revisions": changes}, ensure_ascii=False)


def attest(changes):
    digests = tuple(change_digest(ENVIRONMENT, change) for change in changes)
    return CatalogAuthority(
        environment=ENVIRONMENT,
        revision_digests=digests,
        authorized_operators=frozenset({OPERATOR}),
        approved_changes={
            UUID(change["approval_id"]): pin for change, pin in zip(changes, digests)
        },
        reserved_addresses=frozenset({"operativt-test@example.invalid"}),
    )


def load(changes, authority=None):
    return TeacherSenderCatalog.load(
        encode(changes), environment=ENVIRONMENT, authority=authority or attest(changes),
    )


def test_approved_private_catalog_distinguishes_raw_revision_and_assignment_digests():
    changes = active_history()
    changes = append_change(
        changes, status="pending", subject_id=str(UUID(int=4)), address="syntetisk-b@example.invalid",
    )
    catalog = load(changes)
    assignment = catalog.assignment_for(SUBJECT)
    assert catalog.revision == 3
    assert catalog.environment == ENVIRONMENT
    assert catalog.digest == hashlib.sha256(encode(changes).encode("utf-8")).hexdigest()
    assert assignment.revision == 2
    assert assignment.tenure_id == TENURE
    assert assignment.from_header == "Åsa-Linn på Aveli <syntetisk-larare@example.invalid>"
    assert "syntetisk" not in repr(catalog)
    assert "syntetisk" not in repr(assignment)


@pytest.mark.parametrize("status", ["pending", "inactive", "retired"])
def test_only_active_assignment_can_resolve(status):
    changes = append_change([], status="pending")
    if status != "pending":
        changes = append_change(changes, status=status)
    with pytest.raises(TeacherSenderBlocked, match="sender_assignment_inactive"):
        load(changes).assignment_for(SUBJECT)
    with pytest.raises(TeacherSenderBlocked, match="sender_assignment_missing"):
        load(changes).assignment_for(UUID(int=5))


def test_role_tenure_requires_new_pending_and_new_approval():
    fresh_tenure = UUID(int=7)
    invalid = append_change(active_history(), status="active", tenure_id=str(fresh_tenure))
    with pytest.raises(TeacherSenderBlocked, match="sender_assignment_not_registered"):
        load(invalid)
    pending = append_change(active_history(), status="pending", tenure_id=str(fresh_tenure))
    active = append_change(pending, status="active", tenure_id=str(fresh_tenure))
    assert load(active).assignment_for(SUBJECT).tenure_id == fresh_tenure


def test_no_automatic_release_after_replacement_or_retirement():
    active = active_history()
    retired = append_change(active, status="retired")
    replaced = append_change(active, status="pending", address="ny-syntetisk@example.invalid")
    for history in (retired, replaced):
        for owner in (SUBJECT, UUID(int=10)):
            reused = append_change(
                history, status="pending", subject_id=str(owner),
                address="SYNTETISK-LARARE@example.invalid",
            )
            with pytest.raises(TeacherSenderBlocked, match="sender_address_reserved"):
                load(reused)
    reassigned = append_change(active, status="active", address="ny-syntetisk@example.invalid")
    with pytest.raises(TeacherSenderBlocked, match="sender_assignment_not_registered"):
        load(reassigned)


@pytest.mark.parametrize("address", [
    "SUpport@example.invalid", "INFO@example.invalid", "POSTMASTER@example.invalid", "no-reply@example.invalid",
    "security@example.invalid", "admin@example.invalid", "recovery@example.invalid", "OPERATIVT-TEST@example.invalid",
])
def test_reserved_addresses_include_operator_supplied_service_names(address):
    with pytest.raises(TeacherSenderBlocked, match="sender_address_reserved"):
        load(append_change([], status="pending", address=address))


@pytest.mark.parametrize("address", [
    "syntetisk@example.invalid", "syntetisk@example.invalid", "a@example.invalid,b@example.invalid",
    " a@example.invalid", "x <a@example.invalid>", "a+kund@example.invalid", ".x@example.invalid",
    "a..b@example.invalid", "a@example.invalid\r\nX: test", "syntetisk@example.invalid",
    "a" * 65 + "@example.invalid", None,
])
def test_invalid_mailbox_is_rejected_without_disclosing_it(address):
    with pytest.raises(TeacherSenderBlocked) as caught:
        load(append_change([], status="pending", address=address))
    assert caught.value.reason == "sender_address_invalid"


@pytest.mark.parametrize("name", [
    "", " Anna", "Anna  Berg", "Anna/Berg", "Anna <Test>", "Anna på Aveli",
    "Anna\r\nBerg", "Anna\u202eBerg", "Anna, Berg", "Anna--Berg",
])
def test_unapproved_header_shapes_block(name):
    with pytest.raises(TeacherSenderBlocked, match="sender_display_name_invalid"):
        load(append_change([], status="pending", display_name=name))


@pytest.mark.parametrize("name", ["Åsa-Linn", "Östen Berg", "Nora O’Neill", "Agnès"])
def test_approved_display_name_change_preserves_mailbox(name):
    changed = append_change(active_history(), status="active", display_name=name)
    assert load(changed).assignment_for(SUBJECT).from_header == (
        f"{name} på Aveli <syntetisk-larare@example.invalid>"
    )


def test_both_operator_mandate_and_scoped_approval_are_independently_required():
    changes = active_history()
    authority = attest(changes)
    for denied in (
        replace(authority, authorized_operators=frozenset()),
        replace(authority, approved_changes={}),
        replace(authority, approved_changes={UUID(int=101): authority.revision_digests[-1]}),
    ):
        with pytest.raises(TeacherSenderBlocked, match="sender_assignment_unauthorized"):
            load(changes, denied)
    replayed = append_change(changes, status="inactive", approval_id=changes[0]["approval_id"])
    with pytest.raises(TeacherSenderBlocked, match="sender_assignment_unauthorized"):
        load(replayed)


def test_restart_refuses_dropped_reordered_replaced_or_rewritten_history():
    old = active_history()
    retired = append_change(old, status="retired")
    authority = attest(retired)
    for candidate in (old, retired[::-1], [*old, dict(retired[-1], status="active")]):
        with pytest.raises(TeacherSenderBlocked, match="sender_catalog_history_mismatch"):
            load(candidate, authority)

    fork = [dict(retired[0], display_name="Ann"), *retired[1:]]
    with pytest.raises(TeacherSenderBlocked, match="sender_catalog_history_mismatch"):
        load(fork, attest(fork))
    with pytest.raises(TeacherSenderBlocked, match="sender_assignment_not_registered"):
        load(append_change([], status="active"))


def test_rejects_malformed_documents_and_never_uses_candidate_as_its_own_authority():
    changes = active_history()
    authority = attest(changes)
    raw = encode(changes)
    for malformed in (
        raw.replace('"environment":', '"environment": "untrusted", "environment":', 1),
        raw.replace('"revision": 1', '"revision": true', 1),
        raw.replace('"previous": null', '"previous": "made-up"', 1),
        raw.replace('"operator_id":', '"unreviewed_key":', 1),
        "{malformed", "[]",
    ):
        with pytest.raises(TeacherSenderBlocked):
            TeacherSenderCatalog.load(malformed, environment=ENVIRONMENT, authority=authority)
    with pytest.raises(TeacherSenderBlocked, match="sender_catalog_environment_mismatch"):
        TeacherSenderCatalog.load(raw, environment="other", authority=authority)
    with pytest.raises(TeacherSenderBlocked, match="sender_catalog_environment_mismatch"):
        load(changes, replace(authority, environment="other"))
    assert str(TeacherSenderBlocked("private-value@example.invalid")) == "teacher_sender_blocked"


@pytest.mark.parametrize("raw", ['{"incomplete": "private-value@example.invalid"', "\ud800"])
def test_sanitized_parse_failure_discards_the_parser_exception_with_the_private_payload(raw):
    with pytest.raises(TeacherSenderBlocked, match="sender_catalog_invalid") as caught:
        TeacherSenderCatalog.load(raw, environment=ENVIRONMENT, authority=attest(active_history()))
    assert caught.value.__context__ is None


def test_private_file_admission_compares_the_bytes_read_even_for_equivalent_json(tmp_path):
    history = active_history()
    authority = attest(history)
    path = tmp_path / "synthetic-private-catalog.json"
    approved_bytes = (encode(history) + "\n").encode("utf-8")
    approved_digest = hashlib.sha256(approved_bytes).hexdigest()
    worker = "synthetic-worker"
    control = RolloutState(
        environment=ENVIRONMENT, revision=2, digest=approved_digest, open_for_handoff=True,
        expected_workers=frozenset({worker}), acknowledgements=(WorkerAck(worker, 2, approved_digest),),
        support=None,
    )

    path.write_bytes(approved_bytes)
    approved = TeacherSenderCatalog.load_file(path, environment=ENVIRONMENT, authority=authority)
    assert approved.digest == approved_digest
    assert control.admits(approved, worker)

    for equivalent in (approved_bytes.replace(b"\n", b"\r\n"), b"  " + approved_bytes):
        path.write_bytes(equivalent)
        candidate = TeacherSenderCatalog.load_file(str(path), environment=ENVIRONMENT, authority=authority)
        assert candidate.assignment_for(SUBJECT).from_header == approved.assignment_for(SUBJECT).from_header
        assert candidate.digest == hashlib.sha256(equivalent).hexdigest()
        assert not control.admits(candidate, worker)
        assert approved.digest == approved_digest


def test_file_errors_discard_paths_and_decoding_errors_without_fallback(tmp_path):
    authority = attest(active_history())
    path = tmp_path / "synthetic-private-filename"
    for bad_path in (path, tmp_path, "synthetic-private-filename", None):
        with pytest.raises(TeacherSenderBlocked) as caught:
            TeacherSenderCatalog.load_file(bad_path, environment=ENVIRONMENT, authority=authority)
        assert caught.value.args == ("sender_catalog_unreadable",)
        assert caught.value.__context__ is None

    for invalid_file in (b"\xffsynthetic-private-data", b'{"private":'):
        path.write_bytes(invalid_file)
        with pytest.raises(TeacherSenderBlocked) as caught:
            TeacherSenderCatalog.load_file(path, environment=ENVIRONMENT, authority=authority)
        assert caught.value.args == ("sender_catalog_invalid",)
        assert caught.value.__context__ is None


def test_operator_rotation_preserves_published_authorizations_without_allowing_new_ones():
    initial = active_history()
    initial_authority = attest(initial)
    checkpoint = (len(initial), initial_authority.revision_digests[-1])
    successor = UUID(int=28)

    def rotated_authority(history):
        return replace(
            attest(history), authorized_operators=frozenset({successor}), published_checkpoint=checkpoint,
        )

    # A restart reconstructs both historically authorized events after rotation.
    assert load(initial, rotated_authority(initial)).assignment_for(SUBJECT).revision == 2
    successor_change = append_change(initial, status="inactive", operator_id=str(successor))
    assert load(successor_change, rotated_authority(successor_change)).revision == 3

    old_operator_change = append_change(initial, status="inactive")
    with pytest.raises(TeacherSenderBlocked, match="sender_assignment_unauthorized"):
        load(old_operator_change, rotated_authority(old_operator_change))
    with pytest.raises(TeacherSenderBlocked, match="sender_assignment_unauthorized"):
        load(initial, replace(rotated_authority(initial), approved_changes={}))


def test_published_receipt_rejects_an_independently_rechained_fork():
    original = active_history()
    receipt = (2, attest(original).revision_digests[-1])
    fork = append_change([], status="pending", display_name="Ann")
    fork = append_change(fork, status="active", display_name="Ann")
    with pytest.raises(TeacherSenderBlocked, match="sender_catalog_history_mismatch"):
        load(fork, replace(attest(fork), published_checkpoint=receipt))


@pytest.mark.parametrize("checkpoint", [(0, "x"), (True, "x"), (3, "0" * 64), (2, "bogus"), [1, "x"]])
def test_unusable_published_checkpoint_fails_closed(checkpoint):
    with pytest.raises(TeacherSenderBlocked, match="sender_catalog_history_mismatch"):
        replace(attest(active_history()), published_checkpoint=checkpoint)


def test_a03_identical_approved_display_names_do_not_merge_subjects_or_addresses():
    changes = active_history()
    colleague = UUID(int=60)
    binding = {"subject_id": str(colleague), "tenure_id": str(UUID(int=61)),
               "address": "annan-syntetisk@example.invalid"}
    for status in ("pending", "active"):
        changes = append_change(changes, status=status, **binding)
    catalog = load(changes)
    first, second = catalog.assignment_for(SUBJECT), catalog.assignment_for(colleague)
    assert first.display_name == second.display_name
    assert first.address != second.address
    assert second.from_header == "Åsa-Linn på Aveli <annan-syntetisk@example.invalid>"
