"""Small materialized orders exercised through the ordinary feasibility CLI."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "plan_feasibility.py"
ROOT = SCRIPT.parents[2]
TASKS = "actual_truth/DETERMINED_TASKS"
LAW = "actual_truth/contracts/local_export.md"
REPORT = f"{TASKS}/INSPECT/resultat.json"
OUTPUT = "backend/generated_export.py"
INTENT = "PREP may write backend/generated_export.py"
MEASUREMENT = f"RUNTIME shall consume {REPORT} for the current export template"
RELEASE = "Release Team owns CERT at production certification and returns CERTIFIED_232"
DIAGNOSIS = f"BUILD may use RUNTIME from {REPORT} for diagnostic STOP only"
POLICY = "\n".join(("R1 permits an export for every teacher", INTENT, MEASUREMENT, RELEASE,
                    DIAGNOSIS, "person:owner may approve new writes under backend/",
                    "BUILD may use local:backend-runtime", "BUILD may use external:provider:invented",
                    "BUILD may use mcp:dormant"))


def write(root, path, text):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")


def ref(root, path, quote=None):
    value = {"path": path, "sha256": hashlib.sha256((root / path).read_bytes()).hexdigest()}
    if quote is not None:
        value["quote"] = quote
    return value


def run_git(root, *args):
    return subprocess.check_output(
        ["git", "-c", "core.fsmonitor=false", "-c", "commit.gpgsign=false",
         "-c", "user.name=Local Case", "-c", "user.email=local@example.invalid", *args],
        cwd=root,
    ).decode().strip()


def save_revision(root):
    run_git(root, "add", ".")
    run_git(root, "commit", "-qm", "Materialized local sources")
    return run_git(root, "rev-parse", "HEAD")


def card(task, needs, deps=(), capabilities=(), *, kind="OWNER", mode="execute"):
    return "\n".join((f"input(task={task}, mode={mode})", f"TYPE: {kind}",
                      f"DEPENDS_ON: [{', '.join(deps)}]",
                      f"REQUIRES_CAPABILITIES: [{', '.join(capabilities)}]",
                      f"FEASIBILITY_INPUTS: [{', '.join(needs)}]",
                      "Requirement R1.", "EXPORT_WRITTEN", "RUNTIME_VERIFIED", "CERTIFIED_232", "STOP", OUTPUT))


def present(root, plan):
    file = root / TASKS / "TASK_ORDER.md"
    file.write_text("# Order\n\n```plan-feasibility\n" + json.dumps(plan, indent=2) + "\n```\n",
                    encoding="utf-8")
    return hashlib.sha256(file.read_bytes()).hexdigest()


def check(root, *args, error=None):

    # installed source from the worktree without copying it into the order.
    result = subprocess.run(
        [sys.executable, "-IB", "-c",
         "import runpy, sys; sys.path.insert(0,sys.argv.pop(1)); "
         "runpy.run_module('tools.verification.plan_feasibility',run_name='__main__')",
         str(ROOT), f"{TASKS}/TASK_ORDER.md", *args],
        cwd=root, capture_output=True, text=True,
    )
    if error is not None:
        assert result.returncode == 1, (result.stdout, result.stderr)
        assert error in result.stderr
        return None
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.fixture
def case(tmp_path):
    root = tmp_path
    run_git(root, "init", "-q")
    write(root, LAW, POLICY)
    write(root, "backend/template.py", "print('export')\n")
    subject = ref(root, "backend/template.py")
    observation = {"akt": "RUNTIME", "utfall": "RUNTIME_VERIFIED", "miljö": "disposable",
                   "ursprung": subject["sha256"]}
    write(root, REPORT, json.dumps({"measurements": [observation]}))
    write(root, f"{TASKS}/PREP.md", card("PREP", []))
    write(root, f"{TASKS}/BUILD.md", card("BUILD", ["EXPORT", "RUNTIME"], ["PREP"]))
    candidate = save_revision(root)
    rows = [
        {"consumer": "BUILD", "input": "EXPORT", "when": "before build", "acceptance": "EXPORT_WRITTEN",
         "disposition": "produced", "producer": "PREP", "write_path": OUTPUT, "authority": ref(root, LAW, INTENT)},
        {"consumer": "BUILD", "input": "RUNTIME", "when": "before build", "acceptance": "RUNTIME_VERIFIED",
         "disposition": "available", "environment": "disposable", "authority": ref(root, LAW, MEASUREMENT),
         "subject": subject,
         "evidence": {**ref(root, REPORT), "fields": {
             key: "/measurements/0/" + source for key, source in
             {"input": "akt", "status": "utfall", "environment": "miljö", "subject_sha256": "ursprung"}.items()
         }}},
    ]
    plan = {"candidate": candidate, "through": "BUILD", "architecture": "One producer serves both teachers.",
            "requirements": {"R1": ref(root, LAW, "R1 permits an export for every teacher")},
            "tasks": [{"id": name, "card": ref(root, f"{TASKS}/{name}.md"), "requirements": ["R1"]}
                      for name in ("PREP", "BUILD")], "prerequisites": rows}
    return root, plan


def change_card(root, plan, index, text):
    record = plan["tasks"][index]
    name = record["card"]["path"]
    write(root, name, text)
    record["card"] = ref(root, name)


def test_generate_and_state_zero_do_not_require_the_future_output(case):
    root, plan = case
    form = present(root, plan)
    assert not (root / OUTPUT).exists()
    preview = check(root)
    assert preview["order_sha256"] == form
    assert preview["approval_binding"] == "NOT_CHECKED"
    assert preview["feasible_tasks"] == ["PREP", "BUILD"]
    accepted = check(root, "--approved-sha256", form, "--task", "PREP", "--task", "BUILD")
    assert accepted["approval_binding"] == "MATCH"
    assert accepted["execution_readiness"] == accepted["implementation_result"] == "NOT_MEASURED"
    assert not (root / OUTPUT).exists()
    for args in (["--task", "PREP"], ["--task", "BUILD", "--task", "PREP"]):
        check(root, "--approved-sha256", form, *args, error="Order identity or scope differs")
    check(root, "--approved-sha256", "0" * 64, "--task", "PREP", "--task", "BUILD", error="Order identity or scope differs")


@pytest.mark.parametrize(("damage", "reason"), [
    ("edge", "producer dependency"), ("missing_row", "Missing prerequisite"),
    ("owner", "Unauthorized producer output"), ("write", "Authority does not cover"),
    ("mode", "Unauthorized producer output"), ("issuer", "canonical authority"),
    ("authority", "Missing citation"), ("missing_card", "Evidence file is missing"),
    ("case", "product requirement consumer"), ("path", "Invalid relative path"),
])
def test_bad_prerequisites_cannot_get_a_feasible_result(case, damage, reason):
    root, plan = case
    produced, available = plan["prerequisites"]
    if damage == "edge":
        change_card(root, plan, 1, card("BUILD", ["EXPORT", "RUNTIME"]))
    elif damage == "missing_row":
        plan["prerequisites"].pop()
    elif damage == "owner":
        change_card(root, plan, 0, card("PREP", [], kind="GATE"))
    elif damage == "write":
        produced["write_path"] = "backend/unapproved.py"
    elif damage == "mode":
        change_card(root, plan, 0, card("PREP", [], mode="confirm"))
    elif damage == "issuer":
        write(root, "backend/self.py", MEASUREMENT)
        available["authority"] = ref(root, "backend/self.py", MEASUREMENT)
    elif damage == "authority":
        available["authority"]["quote"] = "No established issuer"
    elif damage == "missing_card":
        (root / plan["tasks"][0]["card"]["path"]).unlink()
    elif damage == "case":
        change_card(root, plan, 1, card("BUILD", ["EXPORT", "RUNTIME"], ["PREP"]).replace("Requirement R1.", ""))
    elif damage == "path":
        available["subject"]["path"] = "backend/.env"
    present(root, plan)
    check(root, error=reason)


@pytest.mark.parametrize(("damage", "reason"), [
    ("environment", "Incorrect evidence value"), ("candidate", "Candidate source"),
    ("current", "Raw file digest mismatch"), ("status", "Incorrect evidence value"),
    ("selector", "lacks measurement field"), ("different_receipt", "Incorrect evidence authority"),
    ("partial", "Incorrect evidence value"),
])
def test_available_requires_the_exact_observation_and_applicable_source(case, damage, reason):
    root, plan = case
    available = plan["prerequisites"][1]
    if damage == "environment":
        available["environment"] = "production"
    elif damage in {"candidate", "current"}:
        write(root, "backend/template.py", "# changed source\n")
        if damage == "candidate":
            available["subject"] = ref(root, "backend/template.py")
    elif damage == "status":
        available["acceptance"] = "STOP"
    elif damage == "selector":
        available["evidence"]["fields"]["status"] = "/planned/results"
    elif damage == "different_receipt":
        available["evidence"]["path"] = "backend/self.json"
    elif damage == "partial":
        available["evidence"]["fields"]["status"] = "/measurements/0/akt"
    present(root, plan)
    check(root, error=reason)


def test_missing_runtime_only_supports_a_bounded_preparation_order(case):
    root, plan = case
    plan["prerequisites"][1] = {
        "consumer": "BUILD", "input": "RUNTIME", "when": "before build", "acceptance": "RUNTIME_VERIFIED",
        "disposition": "unresolved", "reason": "No owner for an isolated normal entry point",
    }
    present(root, plan)
    check(root, error="Claimed feasibility")
    plan["through"] = "PREP"
    form = present(root, plan)
    result = check(root, "--approved-sha256", form, "--task", "PREP")
    assert result["maximum_feasible_tasks"] == result["approved_tasks"] == ["PREP"]
    assert result["boundaries"][0]["consumer"] == "BUILD"
    check(root, "--approved-sha256", form, "--task", "PREP", "--task", "BUILD", error="Order identity or scope differs")
    plan["conditional_through"] = "BUILD"
    present(root, plan)
    check(root, error="Unresolved prerequisite")


def test_certification_is_a_binding_boundary_and_may_be_conditionally_ordered(case):
    root, plan = case
    change_card(root, plan, 1, card("BUILD", ["EXPORT", "CERT"], ["PREP"]))
    row = {"consumer": "BUILD", "input": "CERT", "when": "before first SQL", "acceptance": "CERTIFIED_232",
           "disposition": "external", "owner": "Release Team", "boundary": "production certification",
           "reentry": "independent receipt CERTIFIED_232", "authority": ref(root, LAW, RELEASE)}
    plan["prerequisites"][1] = row
    plan["through"] = "PREP"
    plan["conditional_through"] = "BUILD"
    form = present(root, plan)
    result = check(root, "--approved-sha256", form, "--task", "PREP", "--task", "BUILD")
    assert result["approved_tasks"] == ["PREP", "BUILD"]
    assert result["feasible_tasks"] == ["PREP"]
    assert result["conditional_tasks"] == ["BUILD"]
    row["owner"] = "Unavailable Issuer"
    present(root, plan)
    check(root, error="Unbound external boundary")
    row["owner"] = "Release Team"
    row["reentry"] = "local establishment 231"
    present(root, plan)
    check(root, error="Unbound external boundary")


def test_stop_can_only_support_contractually_authorized_diagnosis(case):
    root, plan = case
    row = plan["prerequisites"][1]
    observed = json.loads((root / REPORT).read_bytes())
    observed["measurements"][0]["utfall"] = "STOP"
    write(root, REPORT, json.dumps(observed))
    plan["candidate"] = save_revision(root)
    row["evidence"].update(ref(root, REPORT))
    row["acceptance"] = "STOP"
    present(root, plan)
    check(root, error="does not establish success")
    row["diagnostic"] = True
    present(root, plan)
    check(root, error="diagnostic use")
    row["authority"] = ref(root, LAW, DIAGNOSIS)
    present(root, plan)
    assert check(root)["feasible_tasks"] == ["PREP", "BUILD"]


@pytest.mark.parametrize(("cap", "with_grant", "reason"), [
    ("local:backend-runtime", False, "Unbound capabilities"),
    ("local:nonexistent", False, "unknown capability"),
    ("external:provider:invented", True, "Unregistered provider"),
    ("mcp:dormant", True, "MCP access is paused"),
])
def test_declarations_do_not_authorize_probing(case, cap, with_grant, reason):
    root, plan = case
    change_card(root, plan, 1, card("BUILD", ["EXPORT", "RUNTIME"], ["PREP"], [cap]))
    if with_grant:
        plan["tasks"][1]["capability_authorities"] = {cap: ref(root, LAW, f"BUILD may use {cap}")}
    present(root, plan)
    check(root, error=reason)


def test_requested_grant_must_fit_canonical_delegation(case):
    root, plan = case
    produced = plan["prerequisites"][0]
    produced["authority"] = {**ref(root, LAW, "person:owner may approve new writes under backend/"),
                             "requested_from": "person:owner", "scope": "backend/"}
    present(root, plan)
    assert check(root)["feasible_tasks"] == ["PREP", "BUILD"]
    produced["write_path"] = "backend-other/generated_export.py"
    present(root, plan)
    check(root, error="Outside the delegated write set")


def test_approved_run_input_can_supply_mode_and_external_dependency_needs_evidence(case):
    root, plan = case
    text = card("BUILD", ["EXPORT", "RUNTIME"], ["PREP", "RUNTIME"])
    change_card(root, plan, 1, text.split("\n", 1)[1])
    plan["tasks"][1]["mode"] = "execute"
    present(root, plan)
    assert check(root)["feasible_tasks"] == ["PREP", "BUILD"]
    change_card(root, plan, 1, text.replace("DEPENDS_ON: [PREP, RUNTIME]", "DEPENDS_ON: [PREP, MISSING]"))
    present(root, plan)
    check(root, error="Unbound predecessor")


def test_changed_live_evidence_stops_the_same_approved_order(case):
    root, plan = case
    form = present(root, plan)
    args = ("--approved-sha256", form, "--task", "PREP", "--task", "BUILD")
    assert check(root, *args)["approval_binding"] == "MATCH"
    old = (root / REPORT).read_bytes()
    write(root, REPORT, '{"status":"REVOKED"}')
    check(root, *args, error="Raw file digest mismatch")


    (root / REPORT).write_bytes(old)
    assert check(root, *args)["approval_binding"] == "MATCH"


def test_capability_permission_never_proves_runtime_and_implicit_database(case):
    root, plan = case
    cap = "local:backend-runtime"
    change_card(root, plan, 1, card("BUILD", ["EXPORT"], ["PREP"], [cap]))
    plan["prerequisites"].pop()
    plan["tasks"][1]["capability_authorities"] = {cap: ref(root, LAW, f"BUILD may use {cap}")}
    present(root, plan)
    check(root, error="capability check to prerequisite")
    plan["tasks"][1]["capability_inputs"] = {cap: "EXPORT"}
    present(root, plan)
    check(root, error="capability check to prerequisite")
    plan["tasks"][1]["capability_inputs"]["local:database"] = "EXPORT"
    present(root, plan)
    check(root, error="authorized measurement owner")


def test_runtime_requires_measured_entrypoint_and_fresh_inputs(case):
    root, plan = case
    runtime, database = "local:backend-runtime", "local:database"
    row = plan["prerequisites"][1]
    change_card(root, plan, 1, card("BUILD", ["EXPORT", "RUNTIME"], ["PREP"], [runtime]))
    task = plan["tasks"][1]
    task["capability_authorities"] = {runtime: ref(root, LAW, f"BUILD may use {runtime}")}
    task["capability_inputs"] = {runtime: "RUNTIME", database: "RUNTIME"}
    present(root, plan)
    check(root, error="Missing execution evidence")
    record = json.loads((root / REPORT).read_bytes())
    record["db"] = {"method": database, "executed": True, "status": "PASS"}
    record["run"] = {"method": runtime, "executed": True, "status": "PASS", "entry": "direct-ASGI",
                     "health": 200, "ready": 200}
    row["evidence"]["gates"] = {
        database: {"capability": "/db/method", "executed": "/db/executed", "result": "/db/status"},
        runtime: {"capability": "/run/method", "executed": "/run/executed", "result": "/run/status",
                  "entrypoint": "/run/entry", "healthz": "/run/health", "readyz": "/run/ready"},
    }

    def apply():
        write(root, REPORT, json.dumps(record))
        plan["candidate"] = save_revision(root)
        row["evidence"].update(ref(root, REPORT))
        present(root, plan)

    apply()
    check(root, error="entrypoint")
    record["run"]["entry"] = "backend.bootstrap.run_server"
    record["run"]["executed"] = False
    apply()
    check(root, error="executed")
    record["run"]["executed"] = True
    apply()
    assert check(root)["feasible_tasks"] == ["PREP", "BUILD"]


def test_authorized_readiness_measurement_is_a_producer_output(case):
    root, plan = case
    runtime, database = "local:backend-runtime", "local:database"
    grant = "PREP may use local:backend-runtime"
    write(root, LAW, POLICY + "\n" + grant)
    # Rebind prior sources to the changed authority, retaining their own quotes.
    for ref_obj in (plan["requirements"]["R1"], *(row["authority"] for row in plan["prerequisites"])):
        ref_obj.update(ref(root, LAW))
    method = "Measure backend.bootstrap.run_server /healthz /readyz through normal entry. LOCAL_RUNTIME_VERIFIED"
    change_card(root, plan, 0, card("PREP", ["RUNTIME"], capabilities=[runtime]) + "\n" + method)
    change_card(root, plan, 1, card("BUILD", ["EXPORT"], ["PREP"], [runtime]) + "\nLOCAL_RUNTIME_VERIFIED")
    plan["prerequisites"][0]["acceptance"] = "LOCAL_RUNTIME_VERIFIED"
    plan["prerequisites"][1]["consumer"] = "PREP"
    plan["prerequisites"][1]["acceptance"] = "ISOLATED_TARGET"
    observation = json.loads((root / REPORT).read_bytes())
    observation["measurements"][0]["utfall"] = "ISOLATED_TARGET"
    write(root, REPORT, json.dumps(observation))
    plan["prerequisites"][1]["evidence"].update(ref(root, REPORT))
    change_card(root, plan, 0, (root / f"{TASKS}/PREP.md").read_text() + "\nISOLATED_TARGET")
    plan["tasks"][0]["capability_authorities"] = {runtime: ref(root, LAW, grant)}
    plan["tasks"][1]["capability_authorities"] = {runtime: ref(root, LAW, f"BUILD may use {runtime}")}
    plan["tasks"][0]["capability_inputs"] = {
        cap: {"input": "RUNTIME", "measures": "LOCAL_RUNTIME_VERIFIED"} for cap in (database, runtime)
    }
    plan["tasks"][1]["capability_inputs"] = {cap: "EXPORT" for cap in (database, runtime)}
    plan["candidate"] = save_revision(root)
    present(root, plan)
    assert check(root)["feasible_tasks"] == ["PREP", "BUILD"]
    # The preparer has not produced this measurement. It will owe separate
    # positive evidence when the approved consumer is actually admitted.
    assert not (root / OUTPUT).exists()
    change_card(root, plan, 0, card("PREP", ["RUNTIME"], capabilities=[runtime])
                + "\nISOLATED_TARGET\nLOCAL_RUNTIME_VERIFIED")
    present(root, plan)
    check(root, error="standard backend checks")


def test_an_old_immutable_card_can_use_consistent_bound_run_input(case):
    root, plan = case
    old = card("PREP", []).replace("FEASIBILITY_INPUTS: []\n", "")
    change_card(root, plan, 0, old)
    plan["tasks"][0]["inputs"] = []
    present(root, plan)
    assert check(root)["feasible_tasks"] == ["PREP", "BUILD"]
    plan["tasks"][1]["inputs"] = ["RUNTIME"]
    present(root, plan)
    check(root, error="Execution inputs differ")


def test_normal_generate_and_state_zero_bind_the_same_validator():
    command = "-m tools.verification.plan_feasibility ORDER.md"
    workflow = (ROOT / "aveli_os/AVELI_EXECUTION_WORKFLOW.md").read_text()
    generation = workflow.split("### MODE: generate", 1)[1].split("### MODE: execute", 1)[0]
    form = (ROOT / "aveli_os/tasks/RUN_DETERMINISTIC_DAG.md").read_text()
    admission = form.split("STATE 0 — ADMIT THE ORDER", 1)[1].split("FOR EACH TASK", 1)[0]
    assert command in generation
    assert command + " --approved-sha256 HEX --task ID" in " ".join(admission.split())


def test_literal_git_paths_allow_swedish_names_spaces_and_brackets(case):
    root, plan = case
    special = 'actual_truth/contracts/Mätning [ägarens "lokala" beslut].md'
    write(root, special, "R1 kräver en rapport")
    plan["candidate"] = save_revision(root)
    plan["requirements"]["R1"] = ref(root, special, "R1 kräver en rapport")
    present(root, plan)
    assert check(root)["feasible_tasks"] == ["PREP", "BUILD"]
