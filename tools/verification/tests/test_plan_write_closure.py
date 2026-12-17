"""Verify consequential writes against immutable local Git objects."""

import copy
import hashlib
import json

import pytest

from tools.verification import plan_write_closure as closure
from tools.verification.plan_feasibility import PlanError
from tools.verification.tests.test_plan_feasibility import run_git, save_revision, write


MANIFEST = "actual_truth/aveli_system_manifest.json"
ROOT_FILE = "words.txt"
SOURCE = "backend/reader.py"
WRITES = [ROOT_FILE, SOURCE]
EXPECTED = {
    ROOT_FILE: ["/governance/processor/code_bindings/0/sha256"],
    SOURCE: ["/governance/processor/code_bindings/1/sha256",
             "/governance/second~1owner/inputs~0copy/0/sha256"],
}


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def put_manifest(root, data):
    write(root, MANIFEST, json.dumps(data, ensure_ascii=False))


@pytest.fixture
def inventory(tmp_path):
    run_git(tmp_path, "init", "-q")
    for path in WRITES:
        write(tmp_path, path, "before")
    write(tmp_path, "old.txt", "unrelated drift")
    first = save_revision(tmp_path)
    pin = {"path": SOURCE, "sha256": sha("before")}
    manifest = {"governance": {
        "processor": {"code_bindings": [
            {"path": ROOT_FILE, "sha256": sha("before"), "sha256_algorithm": "sha256_over_raw_file_bytes"},
            pin.copy()]},
        "second/owner": {"inputs~copy": [pin.copy()]},
        "sealed": {"path": SOURCE, "commit": first, "sha256": sha("before")},
        "snapshot": {"source": SOURCE, "source_sha256_at_ratification": sha("before"),
                     "not_pinned_as_an_ongoing_invariant": True},
        "unrelated": {"path": "old.txt", "sha256": sha("old bytes")},
        "semantic_value": 1,
    }}
    put_manifest(tmp_path, manifest)
    return tmp_path, save_revision(tmp_path), manifest


def changed(root, data):
    data = copy.deepcopy(data)
    for name in WRITES:
        write(root, name, name)
    records = data["governance"]["processor"]["code_bindings"]
    for record in records:
        record["sha256"] = sha(record["path"])
    data["governance"]["second/owner"]["inputs~copy"][0]["sha256"] = sha(SOURCE)
    return data


def test_source_projection_and_candidate_are_exact_and_read_only(inventory):
    repo, base, data = inventory
    assert closure.project(repo, base, WRITES) == EXPECTED
    closure.check_plan(repo, base, WRITES, EXPECTED)
    assert closure.verify_candidate(repo, base, base, WRITES, EXPECTED) == {
        "changed_sources": [], "updated_fields": []}
    after = changed(repo, data)
    put_manifest(repo, after)
    candidate = save_revision(repo)
    write(repo, SOURCE, "newer workbench, excluded from this immutable candidate")
    report = closure.verify_candidate(repo, base, candidate, WRITES, EXPECTED)
    assert report == {"changed_sources": sorted(WRITES),
                      "updated_fields": sorted(p for values in EXPECTED.values() for p in values)}
    assert (repo / SOURCE).read_text().startswith("newer workbench")
    assert json.loads((repo / MANIFEST).read_bytes()) == after


def test_source_only_projection_produces_the_final_document_checked_on_a_separate_commit(inventory):
    repo, base, data = inventory
    expected_document = changed(repo, data)
    source_only = save_revision(repo)
    projected = closure.project_candidate(repo, base, source_only, WRITES, EXPECTED)
    assert projected == expected_document
    assert json.loads((repo / MANIFEST).read_bytes()) == data
    with pytest.raises(PlanError):
        closure.verify_candidate(repo, base, source_only, WRITES, EXPECTED)
    put_manifest(repo, projected)
    run_git(repo, "add", MANIFEST)
    run_git(repo, "commit", "--amend", "--no-edit", "-q")
    final = run_git(repo, "rev-parse", "HEAD")
    assert len(closure.verify_candidate(repo, base, final, WRITES, EXPECTED)["updated_fields"]) == 3
    with pytest.raises(PlanError):
        closure.project_candidate(repo, base, final, WRITES, EXPECTED)


@pytest.mark.parametrize("damage", ["omitted", "extra", "deleted", "new key", "new algorithm", "new source",
                                    "snapshot", "commit", "type", "duplicate key", "wrong hash", "outside"])
def test_protected_remainder_and_complete_candidate_delta(inventory, damage):
    repo, base, data = inventory
    after = changed(repo, data)
    g = after["governance"]
    pin = g["processor"]["code_bindings"][0]
    if damage == "omitted":
        pin["sha256"] = sha("before")
    elif damage == "extra":
        g["unrelated"]["sha256"] = sha("unrelated drift")
    elif damage == "deleted":
        del pin["sha256"]
    elif damage == "new key":
        pin["other"] = 1
    elif damage == "new algorithm":
        pin["sha256_algorithm"] = "md5"
    elif damage == "new source":
        pin["path"] = SOURCE
    elif damage in {"snapshot", "commit"}:
        record, key = ("snapshot", "source_sha256_at_ratification") if damage == "snapshot" else ("sealed", "sha256")
        g[record][key] = sha(SOURCE)
    elif damage == "type":
        g["semantic_value"] = True
    elif damage == "wrong hash":
        pin["sha256"] = sha("third value")
    elif damage == "outside":
        write(repo, "unrelated.py", "other owner's change")
    put_manifest(repo, after)
    if damage == "duplicate key":
        write(repo, MANIFEST, json.dumps(after).replace('"semantic_value": 1', '"semantic_value": 1, "semantic_value": 1'))
    with pytest.raises(PlanError):
        closure.verify_candidate(repo, base, save_revision(repo), WRITES, EXPECTED)


@pytest.mark.parametrize("damaged", ["missing", "duplicate", "other owner"])
def test_declared_fields_cannot_reduce_duplicate_or_substitute_the_inventory(inventory, damaged):
    repo, base, _ = inventory
    declaration = copy.deepcopy(EXPECTED)
    if damaged == "missing":
        declaration[SOURCE].pop()
    elif damaged == "duplicate":
        declaration[SOURCE].append(declaration[SOURCE][0])
    else:
        declaration[SOURCE][0] = "/governance/other/sha256"
    with pytest.raises(PlanError):
        closure.check_plan(repo, base, WRITES, declaration)


def test_freshness_and_unsupported_measurement_are_checked_before_admission(inventory):
    repo, _, data = inventory
    pin = data["governance"]["processor"]["code_bindings"][0]
    pin["sha256"] = sha("stale")
    put_manifest(repo, data)
    with pytest.raises(PlanError):
        closure.project(repo, save_revision(repo), WRITES)
    pin["sha256"] = sha("before")
    data["governance"]["processor"]["code_bindings_algorithm"] = "logical_status_hash"
    put_manifest(repo, data)
    with pytest.raises(PlanError):
        closure.project(repo, save_revision(repo), WRITES)


@pytest.mark.parametrize("role", ["missing_pin", "missing_named_hash", "release", "normative_owner",
                                  "unknown_section", "corrupt_archive"])
def test_missing_identity_or_semantic_owner_blocks_planning_even_under_an_ordinary_path(inventory, role):
    repo, _, data = inventory
    owners = data["governance"]
    if role == "missing_pin":
        del owners["processor"]["code_bindings"][1]["sha256"]
    elif role == "missing_named_hash":
        owners["manual"] = {"asset": SOURCE, "asset_sha256_algorithm": "sha256_over_raw_file_bytes"}
    elif role == "release":
        owners["release"] = {"frozen": {"proof": [{"path": SOURCE, "sha256": sha("before")}]}}
    elif role == "normative_owner":
        owners["norm"] = {"normative_owner": SOURCE, "normative_section_sha256": sha("fragment")}
    elif role == "corrupt_archive":
        owners["sealed"]["sha256"] = sha("other revision")
    else:
        owners["manual"] = {"source": SOURCE, "source_sha256_at_registration": sha("before")}
    put_manifest(repo, data)
    with pytest.raises(PlanError):
        closure.project(repo, save_revision(repo), WRITES)


def test_candidate_must_have_exactly_the_admitted_immutable_parent(inventory):
    repo, base, data = inventory
    write(repo, "other.txt", "concurrent work")
    concurrent = save_revision(repo)
    put_manifest(repo, changed(repo, data))
    candidate = save_revision(repo)
    with pytest.raises(PlanError):
        closure.verify_candidate(repo, base, candidate, WRITES, EXPECTED)
    with pytest.raises(PlanError):
        closure.verify_candidate(repo, "HEAD^", candidate, WRITES, EXPECTED)
    assert len(closure.verify_candidate(repo, concurrent, candidate, WRITES, EXPECTED)["updated_fields"]) == 3


def test_new_source_needs_no_pin_but_never_grants_a_semantic_or_receipt_write(inventory):
    repo, base, _ = inventory
    new = "backend/new-component/data.txt"
    for name in (MANIFEST, "actual_truth/contracts/mandate.md", "aveli_os/AVELI_OPERATING_SYSTEM.md",
                 "ops/deploy.sh", "actual_truth/DETERMINED_TASKS/OLD/attempts/a/resultat.json",
                 "backend/supabase/baseline_v2_slots.lock.json", "tools/verification/plan_write_closure.py",
                 ".GIT/config", "OPS/DEPLOY.SH"):
        with pytest.raises(PlanError):
            closure.project(repo, base, [name])
    write(repo, new, "new output")
    assert closure.verify_candidate(repo, base, save_revision(repo), [new], {new: []}) == {
        "changed_sources": [new], "updated_fields": []}


def test_symlink_and_bound_source_deletion_never_become_raw_digest_updates(inventory):
    repo, base, _ = inventory
    (repo / ROOT_FILE).unlink()
    (repo / ROOT_FILE).symlink_to(SOURCE)
    with pytest.raises(PlanError):
        closure.verify_candidate(repo, base, save_revision(repo), WRITES, EXPECTED)
    run_git(repo, "checkout", "-q", "--detach", base)
    (repo / ROOT_FILE).unlink()
    with pytest.raises(PlanError):
        closure.verify_candidate(repo, base, save_revision(repo), WRITES, EXPECTED)
