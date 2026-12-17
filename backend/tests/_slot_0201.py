"""Real PostgreSQL cases for DPP-PRACTICE-TEACHER-THRESHOLD-AMENDMENT-v1 (slot 0201).

Every fixture is synthetic and rolled back. The owning verifier supplies a disposable
database replayed through the candidate, never a live target.
"""

from pathlib import Path
import sys
from uuid import uuid4

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent / "dpp_b02"))
from core_tests import (  # noqa: E402
    _freeze_issuance, _next_booking, _pass_binding, _peer_credential, _qualify, _response_fixture, seed_core,
)

APPROVAL = ("insert into app.dpp_practice_teacher_approvals(round_id,pin_id,teacher_subject_id,evidence_id,command_id) "
            "values(%s,%s,%s,%s,%s)")


def _refused(conn, operation, reason):
    try:
        with conn.transaction():
            operation()
    except psycopg.Error as exc:
        assert reason in str(exc), str(exc)
    else:
        raise AssertionError("expected refusal: " + reason)


def existing_requirements(conn):
    """Populate both 0200 policy kinds before applying the candidate DDL."""
    return [seed_core(conn, policy_kind=kind, minimum_unique_recipients=2)
            for kind in ("legacy_unique_recipients", "three_diploma_peers_or_one_teacher")]


def published_snapshots(conn, old):
    return [conn.execute(
        "select to_jsonb(d), to_jsonb(v), to_jsonb(p), to_jsonb(r) "
        "from app.dpp_requirement_pins p join app.dpp_requirement_versions v on v.id=p.version_id "
        "join app.dpp_requirement_drafts d on d.id=%s join app.dpp_qualification_rounds r on r.id=p.round_id "
        "where p.id=%s", (world["draft"], world["pin"]),
    ).fetchone() for world in old]


def outside_teacher_evidence(conn, world, offset):
    teacher = uuid4()
    conn.execute("insert into app.auth_subjects(user_id,email,role,onboarding_state) "
                 "values(%s,%s,'teacher','completed')", (teacher, f"{teacher}@example.test"))
    booking = _next_booking(conn, world, teacher, offset)
    return _qualify(conn, world, _response_fixture(conn, world, booking, "teacher"))


def freeze_issue(conn, world, binding, evidence):
    # The actual issuance threshold is a deferred constraint on the frozen rows.
    with conn.transaction():
        conn.execute("set constraints all deferred")
        _freeze_issuance(conn, world, binding, evidence)
        conn.execute("set constraints all immediate")
        conn.execute("set constraints all deferred")


def test_threshold(conn, number):
    world = seed_core(conn, policy_kind="teacher_set_recipients", minimum_unique_recipients=number)
    binding = _pass_binding(conn, world)
    evidence = [outside_teacher_evidence(conn, world, i + 1) for i in range(number)]
    _refused(conn, lambda: freeze_issue(conn, world, binding, evidence[:-1]), "dpp_issuance_branch_threshold_missing")
    assert conn.execute("select count(*) from app.dpp_issuance_bindings where round_id=%s",
                        (world["round"],)).fetchone() == (0,)
    freeze_issue(conn, world, binding, evidence)
    assert conn.execute("select count(distinct recipient_subject_id) from app.dpp_issuance_branch_evidence "
                        "where credential_id=%s", (world["credential"],)).fetchone() == (number,)


def test_shared_recipient_and_family_teacher(conn):
    world = seed_core(conn, policy_kind="teacher_set_recipients", minimum_unique_recipients=2)
    recipient = world["recipient"]
    conn.execute("update app.auth_subjects set role='teacher' where user_id=%s", (recipient,))
    diploma = _peer_credential(conn, world, recipient)
    first = _qualify(conn, world, _response_fixture(conn, world, world["booking"], "teacher"))
    again = _next_booking(conn, world, recipient, 1)
    second = _qualify(conn, world, _response_fixture(conn, world, again, "diploma_peers", diploma))
    binding = _pass_binding(conn, world)
    _refused(conn, lambda: freeze_issue(conn, world, binding, [first, second]), "dpp_issuance_branch_threshold_missing")
    freeze_issue(conn, world, binding, [first, outside_teacher_evidence(conn, world, 2)])

    own = seed_core(conn, policy_kind="teacher_set_recipients", minimum_unique_recipients=10)
    booking = _next_booking(conn, own, own["teacher"], 1)
    evidence = _qualify(conn, own, _response_fixture(conn, own, booking, "teacher"))
    freeze_issue(conn, own, _pass_binding(conn, own), [evidence])


def test_approval_retention(conn, world, inventory):
    evidence = outside_teacher_evidence(conn, world, 1)
    conn.execute(APPROVAL, (world["round"], world["pin"], world["teacher"], evidence["evidence"], uuid4()))
    lookup = "select to_jsonb(a) from app.dpp_practice_teacher_approvals a where round_id=%s"
    before = conn.execute(lookup, (world["round"],)).fetchone()
    assert before and before[0]["evidence_id"] == str(evidence["evidence"])
    # Exercise the count specification actually used by the account-deletion planner.
    from app.repositories.account_deletion import _DEPENDENCY_COUNT_SPECS
    spec, = [s for s in _DEPENDENCY_COUNT_SPECS if s.surface == inventory["surface"]]
    assert spec.query == inventory["query"] and not spec.blocking_when_present
    for who in (world["teacher"], world["learner"]):
        assert conn.execute(spec.query, (who,)).fetchone() == (1,)
    assert conn.execute(spec.query, (world["admin"],)).fetchone() == (0,)
    _refused(conn, lambda: conn.execute("delete from app.dpp_practice_teacher_approvals where round_id=%s", (world["round"],)),
             "dpp_immutable_evidence")
    _refused(conn, lambda: conn.execute("update app.dpp_practice_teacher_approvals set command_id=%s where round_id=%s",
                                        (uuid4(), world["round"])), "dpp_immutable_evidence")
    freeze_issue(conn, world, _pass_binding(conn, world), [evidence])
    _refused(conn, lambda: conn.execute("update app.auth_subjects set deletion_state='deletion_requested', "
                                        "deletion_requested_at=now() where user_id=%s", (world["learner"],)),
             "dpp_active_booking_prevents_account_closure")
    closed = conn.execute("update app.dpp_practice_bookings set status='cancelled', cancelled_at=clock_timestamp(), "
                          "cancelled_by_subject_id=provider_subject_id where round_id=%s and status='accepted' returning id",
                          (world["round"],)).fetchall()
    assert len(closed) == 2
    # The final domain state used by the deletion executor removes mail access but keeps
    # the stable subject key. Both ends of the preserved approval still count.
    for who in (world["teacher"], world["learner"]):
        conn.execute("update app.auth_subjects set deletion_state='deletion_requested', deletion_requested_at=now() "
                     "where user_id=%s", (who,))
        conn.execute("update app.auth_subjects set deletion_state='tombstoned', tombstoned_at=now(), email=null, "
                     "deletion_reason='synthetic verifier', deletion_review_required=false where user_id=%s", (who,))
        assert conn.execute(spec.query, (who,)).fetchone() == (1,)
    assert conn.execute(lookup, (world["round"],)).fetchone() == before


def run(conn):
    cases = []

    def proof(name, value=True):
        assert value, name
        cases.append({"case": name, "status": "PASS"})

    with conn.transaction(force_rollback=True):
        own = seed_core(conn, policy_kind="teacher_set_recipients", minimum_unique_recipients=4)
        stored = conn.execute("select policy_kind,minimum_unique_recipients from app.dpp_requirement_versions where id=%s",
                              (own["requirement_version"],)).fetchone()
        proof("policy.teacher_set_number_is_stored_on_draft_and_version", stored == ("teacher_set_recipients", 4))
        for number in (0, 11):
            _refused(conn, lambda: seed_core(conn, policy_kind="teacher_set_recipients", minimum_unique_recipients=number),
                     "dpp_requirement_drafts_check")
        _refused(conn, lambda: conn.execute(
            "insert into app.dpp_requirement_drafts(family_id,revision,policy_kind,required_duration_minutes,method_text,"
            "reflection_template_id,authored_by_subject_id) values(%s,2,'teacher_set_recipients',30,'x',%s,%s)",
            (own["family"], own["template"], own["teacher"])), "dpp_requirement_drafts_check")
        proof("policy.number_must_be_one_to_ten")
        legacy = seed_core(conn)
        fixed = seed_core(conn, policy_kind="three_diploma_peers_or_one_teacher")
        proof("policy.older_kinds_still_publish", legacy["requirement_version"] and fixed["requirement_version"])

        _refused(conn, lambda: conn.execute(APPROVAL, (fixed["round"], fixed["pin"], fixed["teacher"], uuid4(), uuid4())),
                 "dpp_teacher_approval_policy_mismatch")
        _refused(conn, lambda: conn.execute(APPROVAL, (own["round"], own["pin"], own["admin"], uuid4(), uuid4())),
                 "dpp_teacher_approval_not_family_teacher")
        _refused(conn, lambda: conn.execute(APPROVAL, (own["round"], own["pin"], fixed["teacher"], uuid4(), uuid4())),
                 "dpp_teacher_approval_not_family_teacher")
        _refused(conn, lambda: conn.execute(APPROVAL, (own["round"], own["pin"], own["teacher"], uuid4(), uuid4())),
                 "dpp_teacher_approval_evidence_missing")
        proof("approval.only_the_family_teacher_under_the_new_policy_with_real_evidence")
        proof("fulfilment.nothing_frozen_is_not_fulfilled", conn.execute(
            "select app.dpp_teacher_set_practice_fulfilled(%s,%s,%s,1)", (uuid4(), own["round"], own["family"])).fetchone()[0] is False)
        for role in ("anon", "authenticated"):
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                assert not conn.execute("select has_table_privilege(%s,'app.dpp_practice_teacher_approvals',%s)",
                                        (role, privilege)).fetchone()[0], (role, privilege)
        proof("approval.table_is_backend_only", conn.execute(
            "select relrowsecurity from pg_class where oid='app.dpp_practice_teacher_approvals'::regclass").fetchone()[0])
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "slot201_inventory", Path(__file__).resolve().parents[1] / "app/repositories/dpp_substrate_inventory.py")
        inventory = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(inventory)
        entry = [e for e in inventory.PRACTICE_THRESHOLD_DEPENDENCIES if e["surface"] == "app.dpp_practice_teacher_approvals"]
        assert not [e for e in inventory.DPP_SUBSTRATE_DEPENDENCIES if e["surface"] == "app.dpp_practice_teacher_approvals"]
        proof("deletion.inventory_counts_the_new_table_without_blocking", len(entry) == 1
              and entry[0]["blocking_when_present"] is False
              and conn.execute(entry[0]["query"], (uuid4(),)).fetchone()[0] == 0)
        for number in (1, 3, 10):
            test_threshold(conn, number)
            proof(f"issuance.refuses_below_and_accepts_at_{number}_distinct_recipients")
        test_shared_recipient_and_family_teacher(conn)
        proof("issuance.one_person_with_two_roles_counts_once_and_family_teacher_suffices")
        test_approval_retention(conn, own, entry[0])
        proof("deletion.populated_approval_survives_both_subject_tombstones_and_is_non_blocking")
    return cases


def executed_deletion(conn):
    """Run the existing deletion planner/executor on committed local approval data."""
    import os
    import subprocess

    assert conn.info.hostaddr == "127.0.0.1" and conn.info.dbname == "slot201_canonical"
    with conn.transaction():
        world = seed_core(conn, policy_kind="teacher_set_recipients", minimum_unique_recipients=10)
        evidence = outside_teacher_evidence(conn, world, 1)
        conn.execute(APPROVAL, (world["round"], world["pin"], world["teacher"], evidence["evidence"], uuid4()))
        freeze_issue(conn, world, _pass_binding(conn, world), [evidence])
        conn.execute("update app.dpp_practice_bookings set status='cancelled', cancelled_at=clock_timestamp(), "
                     "cancelled_by_subject_id=provider_subject_id where round_id=%s", (world["round"],))
    row = "select to_jsonb(a) from app.dpp_practice_teacher_approvals a where round_id=%s"
    before = conn.execute(row, (world["round"],)).fetchone()
    assert before and before[0]["teacher_subject_id"] == str(world["teacher"])
    root = Path(__file__).resolve().parents[2]
    url = f"postgresql://postgres@127.0.0.1:{conn.info.port}/{conn.info.dbname}"
    env = dict(os.environ, DATABASE_URL=url, DATABASE_NAME=conn.info.dbname, AVELI_TEST_DATABASE_URL=url,
               PYTHONPATH=os.pathsep.join([str(root / "backend"), str(root)]))
    subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), str(world["learner"])], env=env, check=True)
    assert conn.execute(row, (world["round"],)).fetchone() == before
    assert conn.execute("select deletion_state::text,email from app.auth_subjects where user_id=%s",
                        (world["learner"],)).fetchone() == ("tombstoned", None)


async def _delete_local_learner(learner):
    from uuid import UUID
    from app import db
    from app.repositories import account_deletion
    from app.services import account_deletion_service

    learner = UUID(learner)
    async with db.pool:
        async with db.pool.connection() as conn:
            assert conn.info.hostaddr == "127.0.0.1" and conn.info.dbname == "slot201_canonical"
        surface = "app.dpp_practice_teacher_approvals"
        deps = await account_deletion.inspect_dependency_graph(learner)
        item, = [r for r in deps if r['surface'] == surface]
        assert item['row_count'] == 1 and item['blocking'] is False
        preview = await account_deletion_service.build_account_deletion_dry_run(user_id=learner, actor_user_id=learner)
        result = await account_deletion.execute_account_deletion_app_mutations(
            user_id=learner, actor_user_id=learner, request_reason="slot0201_retention_proof",
            dry_run_digest=preview["dry_run_digest"], target_snapshot=preview["target"],
            anonymized_display_name="Borttaget konto",
        )
        assert result['subject_tombstoned'] and 'auth_subject_tombstoned' in result['mutations_performed']


if __name__ == '__main__':
    import asyncio
    asyncio.run(_delete_local_learner(sys.argv[1]))
