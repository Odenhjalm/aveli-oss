"""Approved plan revisions use the existing CLI and are bounded by the initial grant."""

import hashlib
import json

import pytest

from tools.verification.tests import test_plan_feasibility as base


case = base.case
TASKS = base.TASKS
LAW = base.LAW
ORIGINAL = f"{TASKS}/TASK_ORDER.md"
REVISED = f"{TASKS}/REVISED.md"
STEP = "backend/generated_stage.py"
RULE = f"MAKE may write {STEP}."


def put(root, path, plan):
    raw = "# Order\n\n```plan-feasibility\n" + json.dumps(plan, indent=2) + "\n```\n"
    base.write(root, path, raw)
    return hashlib.sha256(raw.encode()).hexdigest()


def cli(root, *args, error=None):
    import subprocess
    import sys

    got = subprocess.run([sys.executable, "-IB", "-c",
        "import runpy,sys;sys.path.insert(0,sys.argv.pop(1));"
        "runpy.run_module('tools.verification.plan_feasibility',run_name='__main__')",
        str(base.ROOT), REVISED, *args], cwd=root, capture_output=True, text=True)
    if error is not None:
        assert got.returncode == 1, (got.returncode, got.stdout, got.stderr)
        assert error in got.stderr
        return None
    assert got.returncode == 0, got.stderr
    return json.loads(got.stdout)


@pytest.fixture
def delegated(case):
    root, plan = case
    law = base.POLICY + "\n" + RULE
    base.write(root, LAW, law)
    for obj in [plan["requirements"]["R1"], *(row["authority"] for row in plan["prerequisites"])]:
        obj.update(base.ref(root, LAW))
    plan["candidate"] = base.save_revision(root)
    plan["delegated_adaptation"] = {
        "objective": "R1", "consumers": ["BUILD"], "operations": ["prepare", "rewire", "retry", "split"],
        "capabilities": [], "write_paths": ["backend/"], "limits": {"units": 2}, "revision_path": REVISED,
    }
    original = put(root, ORIGINAL, plan)
    seal = base.save_revision(root)
    finding = f"{TASKS}/TECHNICAL-FINDING.md"
    base.write(root, finding, "BUILD requires a synchronized archive index.")
    make = base.card("MAKE", []) + f"\nFINAL_INDEX\nADAPTATION_WRITES: [{STEP}]\n{STEP}"
    base.write(root, f"{TASKS}/MAKE.md", make)
    revised = json.loads(json.dumps(plan))
    original_card = (root / f"{TASKS}/BUILD.md").read_text()
    # The previously fixed technical algorithm already states its requirements.

    consumer = original_card.replace("DEPENDS_ON: [PREP]", "DEPENDS_ON: [PREP, MAKE]").replace(
        "FEASIBILITY_INPUTS: [EXPORT, RUNTIME]", "FEASIBILITY_INPUTS: [EXPORT, RUNTIME, INDEX]")
    vcard = f"{TASKS}/r2/BUILD.md"
    base.write(root, vcard, consumer)
    revised["tasks"][1]["card"] = base.ref(root, vcard)
    revised["tasks"].insert(1, {"id": "MAKE", "card": base.ref(root, f"{TASKS}/MAKE.md"), "requirements": ["R1"]})
    revised["prerequisites"].append({"consumer": "BUILD", "input": "INDEX", "when": "before build",
        "acceptance": "EXPORT_WRITTEN", "disposition": "produced", "producer": "MAKE",
        "write_path": STEP, "authority": base.ref(root, LAW, RULE)})
    revised["candidate"] = base.save_revision(root)
    revised["adaptation"] = {"base_commit": seal, "finding": base.ref(root, finding, "BUILD requires"),
        "justification": "Generate the missing index for the already specified archive.", "receipts": [],
        "changes": {"MAKE": {"consumer": "BUILD", "operation": "prepare", "writes": [STEP], "resources": {"units": 2}}}}
    put(root, REVISED, revised)
    return root, original, revised


def original_args(original):
    return ["--adapt-from", ORIGINAL, "--approved-sha256", original, "--task", "PREP", "--task", "BUILD"]


def test_preparation_preserves_the_original_decision_and_checks_committed_effective_bytes(delegated):
    root, original, plan = delegated
    preview = cli(root, "--adapt-from", ORIGINAL)
    assert preview["approval_binding"] == "DELEGATION_PREVIEW"
    cli(root, *original_args(original), error="Missing sealed file")
    base.save_revision(root)
    accepted = cli(root, *original_args(original))
    assert accepted["original_order_sha256"] == original
    assert accepted["approved_tasks"] == ["PREP", "MAKE", "BUILD"]
    assert accepted["resource_reservations"] == {"units": 2}
    assert accepted["execution_readiness"] == "NOT_MEASURED"
    cli(root, "--approved-sha256", accepted["order_sha256"], "--task", "MAKE", error="original delegation source")
    cli(root, *original_args(accepted["order_sha256"]), error="Order identity or scope differs")


@pytest.mark.parametrize(("damage", "reason"), [
    ("grant", "Delegation or revision path changed or unbound"), ("product", "product outcome"), ("meaning", "business rule"),
    ("mode", "Type or execution mode"), ("budget", "resource limit"),
    ("scope", "Write scope"), ("free", "Dependency changes"), ("authority", "governing source"),
    ("diagnosis", "Finding"), ("order", "Original order"), ("consumer", "Missing producer dependency"),
])
def test_unapproved_or_unconnected_plan_changes_stop_in_preview(delegated, damage, reason):
    root, _, plan = delegated
    change = plan["adaptation"]["changes"]["MAKE"]
    task = plan["tasks"][-1]
    path = task["card"]["path"]
    if damage == "grant":
        plan["delegated_adaptation"]["write_paths"] = ["other/"]
    elif damage == "product":
        plan["architecture"] = "Create a different product."
    elif damage in {"meaning", "mode", "consumer"}:
        text = (root / path).read_text()
        text = {"meaning": text + "\nBypass the usual checks.", "mode": text.replace("mode=execute", "mode=confirm"),
                "consumer": text.replace("[PREP, MAKE]", "[PREP]")}[damage]
        base.write(root, path, text)
        task["card"] = base.ref(root, path)
    elif damage == "budget":
        change["resources"]["units"] = 3
    elif damage == "scope":
        change["writes"] = ["other/product.py"]
    elif damage == "free":
        change["operation"] = "rewire"
    elif damage == "authority":
        path = "actual_truth/contracts/new_grant.md"
        base.write(root, path, RULE)
        plan["prerequisites"][-1]["authority"] = base.ref(root, path, RULE)
        # Keep the immutable approval without this later source.
        plan["candidate"] = base.save_revision(root)
        reason = "Missing sealed file"
    elif damage == "diagnosis":
        plan["adaptation"]["finding"]["quote"] = "requires"
    elif damage == "order":
        # The input graph remains valid when an independent preparer is first.
        plan["tasks"] = [plan["tasks"][1], plan["tasks"][0], task]
        # An authorized preparer can run earlier. Test that changing the
        # original end to a shorter intermediate task instead gets rejected.
        plan["through"] = "PREP"
        reason = "approved boundary"
    put(root, REVISED, plan)
    cli(root, "--adapt-from", ORIGINAL, error=reason)


def test_sequential_revisions_cannot_reset_or_replay_the_budget_history(delegated):
    root, original, plan = delegated
    first = base.save_revision(root)
    first_hash = cli(root, *original_args(original))["order_sha256"]
    # Create a real, sealed initial attempt for the prepared task.
    proof = f"{TASKS}/MAKE"
    record = {"task": "MAKE", "status": "STOP", "order_sha256": first_hash, "candidate_commit": first}
    base.write(root, f"{proof}/resultat.json", json.dumps(record))
    base.write(root, f"{proof}/RESULTAT.md", "STOP after consuming the reserved units.")
    attempt = base.save_revision(root)
    old_candidate = plan["candidate"]
    plan["candidate"] = attempt
    plan["adaptation"]["receipts"] = [{"task": "MAKE", "status": "STOP", "status_field": "status", "commit": attempt,
        "files": [base.ref(root, f"{proof}/RESULTAT.md"), base.ref(root, f"{proof}/resultat.json")]}]
    plan["adaptation"]["justification"] = "Reassess the recorded preparation."
    put(root, REVISED, plan)
    cli(root, "--adapt-from", ORIGINAL, error="most recently sealed")
    plan["adaptation"]["previous_sha256"] = first_hash
    plan["adaptation"]["changes"]["MAKE"]["resources"]["units"] = 1
    put(root, REVISED, plan)
    cli(root, "--adapt-from", ORIGINAL, error="started technical task")
    plan["candidate"] = old_candidate
    put(root, REVISED, plan)
    cli(root, "--adapt-from", ORIGINAL, error="Git evidence")
    plan["candidate"] = attempt
    plan["adaptation"]["changes"]["MAKE"]["resources"]["units"] = 2
    plan["adaptation"]["receipts"] = []
    put(root, REVISED, plan)
    cli(root, "--adapt-from", ORIGINAL, error="attempt or receipt omitted")


def test_inline_dependency_list_does_not_consume_a_following_safety_bullet():
    from tools.verification.plan_adaptation import protected_card

    before = "DEPENDS_ON: [A]\n- Halt before production.\nFEASIBILITY_INPUTS: []\n- Require fresh evidence.\n"
    revised = before.replace("DEPENDS_ON: [A]", "DEPENDS_ON: [A, REPAIR]")
    assert protected_card(before) == protected_card(revised)
    assert protected_card(before) != protected_card(revised.replace("- Halt before production.\n", ""))
    assert protected_card(before) != protected_card(revised.replace("- Require fresh evidence.\n", ""))
    assert protected_card("DEPENDS_ON:\n- A\n- B\nKeep this.\n") == "Keep this.\n"


def test_an_unknown_stopped_state_never_becomes_a_verified_success(delegated):
    root, original, plan = delegated
    approved = plan["adaptation"]["base_commit"]
    receipt = f"{TASKS}/BUILD"
    candidate = base.run_git(root, "rev-parse", "HEAD")
    record = {"task": "BUILD", "status": "UNRECOGNIZED", "order_sha256": original, "candidate_commit": candidate}
    base.write(root, f"{receipt}/resultat.json", json.dumps(record))
    base.write(root, f"{receipt}/RESULTAT.md", "Unknown disposition")
    # Keep the draft order out of the receipt seal.
    base.run_git(root, "add", receipt)
    base.run_git(root, "commit", "-qm", "Seal unknown disposition")
    seal = base.run_git(root, "rev-parse", "HEAD")
    plan["candidate"] = seal
    plan["adaptation"]["receipts"] = [{"task": "BUILD", "status": "UNRECOGNIZED", "status_field": "status",
        "commit": seal, "files": [base.ref(root, f"{receipt}/RESULTAT.md"), base.ref(root, f"{receipt}/resultat.json")]}]
    assert approved != seal
    put(root, REVISED, plan)
    cli(root, "--adapt-from", ORIGINAL, error="Unresolved stop")


def test_a_write_grant_does_not_give_a_preparer_the_power_to_change_its_own_authority(case):
    from tools.verification.plan_adaptation import within
    from tools.verification.plan_feasibility import PlanError

    with pytest.raises(PlanError, match="Protected mutation target"):
        within("actual_truth/contracts/local_export.md", ["actual_truth/"])
    assert within("backend/generated_export.py", ["backend/"])


def test_an_earlier_sealed_receipt_and_affected_task_cannot_be_substituted(delegated):
    root, _, plan = delegated
    plan["adaptation"]["receipts"] = [{"task": "PREP", "status": "PASS", "status_field": "status",
        "commit": plan["candidate"], "files": [
            {"path": f"{TASKS}/PREP/RESULTAT.md", "sha256": "0"*64},
            {"path": f"{TASKS}/PREP/resultat.json", "sha256": "0"*64},
        ]}]
    put(root, REVISED, plan)
    cli(root, "--adapt-from", ORIGINAL, error="Incorrect sealed receipt")
