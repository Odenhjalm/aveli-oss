"""Read-only consequential-write checks for an explicitly delegated technical act.

The order consumer supplies exact authorized ordinary paths. project() computes
their raw-byte manifest fields on the planning commit. check_plan() compares
that complete map to the versioned order. verify_candidate() repeats the
measurement on the admitted parent and compares the *whole* child commit.
project_candidate() returns the projected manifest from a source-only sibling
of that final child. Neither function changes the Git tree or working files.
Approval, the single-winner reservation, acceptance of the work itself and the
subsequent receipt seal belong to their existing consumers.
"""

import json
import os
from pathlib import PurePosixPath
import re

from tools.verification.plan_feasibility import digest, git, names, need, safe_path, unique_object


MANIFEST = "actual_truth/aveli_system_manifest.json"
TASKS = "actual_truth/DETERMINED_TASKS/"
RAW_ALGORITHMS = {
    "sha256_over_raw_file_bytes",
    "sha256_over_final_raw_file_bytes_lf_only_equal_to_lf_normalized_utf8",
    "sha256_over_raw_bytes_of_each_file_checked_by_load_authority_before_the_first_statement_an_edited_instrument_refuses_removal_reviewed_code_mismatch",
}
SEMANTIC_ROLE = re.compile(
    r"(?:^|_)(?:ratification|certificate|certification|receipt|release|production|decision|"
    r"prechange|historical|normative|approval|approved|predecessor)(?:_|$)", re.I)
RAW_SOURCE_COLLECTIONS = {"code_bindings", "source_bindings", "implementation_bindings", "verified_source_bindings"}
PROTECTED = {
    MANIFEST, "actual_truth/aveli_system_decisions.md", "backend/supabase/baseline_v2_slots.lock.json",
    ".gitmodules", ".gitattributes", "fly.toml", "fly.apple-sandbox.toml", "netlify.toml",
    "backend/tests/test_manifest_ledger_bindings.py",
    "tools/verification/capability_router.py", "tools/verification/plan_feasibility.py",
    "tools/verification/plan_adaptation.py", "tools/verification/plan_attempts.py",
    "tools/verification/plan_write_closure.py",
}


def _ordinary(name):
    safe_path(name)
    folded = safe_path(name.casefold())
    path = PurePosixPath(folded)
    need(not any(ord(c) < 32 or ord(c) == 127 for c in name) and not (set(name) & set("*?[]")),
         f"Write target must be an exact path: {name}")
    need(folded not in PROTECTED and not folded.startswith((
        "ops/",
        "aveli_os/", "actual_truth/contracts/", "actual_truth/operational_decisions/",
        ".github/", "backend/supabase/baseline_v2_slots/", "backend/bootstrap/baseline_v2",
        "tools/verification/tests/test_plan_", "tools/verification/tests/test_deterministic_dag_form",
    )), f"Protected write target: {name}")
    if folded.startswith(TASKS.casefold()):
        relative = PurePosixPath(folded[len(TASKS):])
        need(not (len(relative.parts) == 1 and relative.suffix == ".md")
             and not {"kort", "attempts", "försök"}.intersection(relative.parts)
             and path.name.lower() not in {"task_order.md", "resultat.md", "resultat.json"},
             f"Protected card or receipt: {name}")


def _tree(root, revision):
    need(isinstance(revision, str) and re.fullmatch(r"[a-f0-9]{40}", revision)
         and git(root, "cat-file", "-t", revision) == b"commit\n", "Full Git commit ID required")
    tree = {}
    for row in git(root, "ls-tree", "-r", "-t", "-z", revision).split(b"\0"):
        if row:
            header, name = row.split(b"\t", 1)
            mode, _, oid = header.split()
            tree[os.fsdecode(name)] = (mode, oid.decode("ascii"))
    return tree


def _regular(tree, name):
    """A missing future source is valid only below actual directory entries."""
    for parent in PurePosixPath(name).parents:
        entry = tree.get(parent.as_posix())
        need(not entry or entry[0] == b"040000", f"Invalid parent directory: {name}")
    entry = tree.get(name)
    need(not entry or entry[0] in {b"100644", b"100755"}, f"Regular file required: {name}")
    return entry


def _manifest(root, tree):
    entry = _regular(tree, MANIFEST)
    need(entry, "Manifest missing at the bound Git revision")
    data = json.loads(git(root, "cat-file", "blob", entry[1]), object_pairs_hook=unique_object,
                      parse_constant=lambda value: need(False, f"Invalid JSON number: {value}"))
    need(isinstance(data, dict), "Manifest root must be an object")
    return data


def _fields(root, node, sources, tree, path=(), algorithms=()):
    """P279L sibling pairing, including repository-root sources and array owners."""
    if isinstance(node, list):
        for i, item in enumerate(node):
            yield from _fields(root, item, sources, tree, (*path, str(i)), algorithms)
    if not isinstance(node, dict):
        return
    for role, name in node.items():
        if isinstance(name, str) and name in sources:
            need(not SEMANTIC_ROLE.search(role), f"Technical source controls protected semantics at {role}/{name}")
            has_raw_role = role == "path" and ("commit" in node or "sha256_algorithm" in node
                                                or bool(RAW_SOURCE_COLLECTIONS.intersection(path[-2:])))
            need(not has_raw_role or "sha256" in node, f"Missing required raw digest: {name}")
            need(f"{role}_sha256_algorithm" not in node or f"{role}_sha256" in node,
                 f"Missing value for the declared hash rule: {name}")
    for key, value in node.items():
        if key == "sha256" or key.endswith("_sha256") or "_sha256_at_" in key:
            prefix = key.partition("_sha256")[0]
            source = node.get(prefix) if key != "sha256" else None
            if not isinstance(source, str) or (source not in tree and source not in sources):
                alias = {"sha256": "path", "slot_sha256": "terminal_slot_path"}.get(key)
                source = node.get(alias)
            if isinstance(source, str) and source in sources:
                # Receipt and historical bindings keep their own precise bytes.
                if key == "sha256" and "commit" in node:
                    need(isinstance(node["commit"], str) and re.fullmatch(r"[a-f0-9]{40}", node["commit"]),
                         f"Invalid historical source revision: {source}")
                    revision = node["commit"]
                    need(git(root, "cat-file", "-t", revision) == b"commit\n"
                         and digest(git(root, "cat-file", "blob", f"{revision}:{source}")) == value,
                         f"Historical source binding mismatch: {source}")
                    continue
                if "_at_ratification" in key and any("not_pinned_as_an_ongoing_invariant" in k for k in node):
                    continue
                parts = (*path, key)
                pointer = "/" + "/".join(k.replace("~", "~0").replace("/", "~1") for k in parts)
                need(key == "sha256" or key.endswith("_sha256"), f"Unknown field measurement at {pointer}")
                need(not any(SEMANTIC_ROLE.search(k) for k in parts), f"Protected semantic binding: {pointer}")
                declared = algorithms + tuple(node[k] for k in (f"{key}_algorithm", "algorithm") if k in node)
                need(all(isinstance(a, str) and a in RAW_ALGORITHMS for a in declared),
                     f"Unknown raw hash rule at {pointer}")
                need(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value),
                     f"Invalid previous digest at {pointer}")
                yield source, pointer, value
        if isinstance(value, (dict, list)):
            inherited = tuple(node[k] for k in (f"{key}_algorithm", f"{key}_sha256_algorithm") if k in node)
            yield from _fields(root, value, sources, tree, (*path, key), algorithms + inherited)


def _review(root, base, writes):
    names(writes, "writes")
    for name in writes:
        _ordinary(name)
    tree = _tree(root, base)
    entries = {name: _regular(tree, name) for name in writes}
    manifest = _manifest(root, tree)
    pins = {name: [] for name in writes}
    measured = {}
    for name, pointer, pinned in _fields(root, manifest, entries, tree):
        need(entries[name], f"Missing bound original file: {name}")
        if name not in measured:
            measured[name] = digest(git(root, "cat-file", "blob", entries[name][1]))
        need(measured[name] == pinned, f"Previous value differs from the original file: {pointer}")
        pins[name].append(pointer)
    return {name: sorted(pins[name]) for name in sorted(pins)}, tree, manifest


def project(root, base, writes):
    """Return all permitted consequential fields, grouped by authorized source."""
    return _review(root, base, writes)[0]


def check_plan(root, base, writes, expected):
    actual = project(root, base, writes)
    need(actual == expected, "Declared derived fields differ from the complete set of owners for the write scope")
    return actual


def _set_digest(node, pointer, value):
    tokens = [k.replace("~1", "/").replace("~0", "~") for k in pointer[1:].split("/")]
    for token in tokens[:-1]:
        node = node[int(token)] if isinstance(node, list) else node[token]
    node[tokens[-1]] = value


def _candidate_projection(root, base, candidate, writes, expected, *, source_only):
    pins, before, predicted = _review(root, base, writes)
    need(pins == expected, "Candidate derived fields differ from the owners approved in the order")
    if base == candidate:
        return predicted, {"changed_sources": [], "updated_fields": []}
    after = _tree(root, candidate)
    parents = git(root, "show", "-s", "--format=%P", candidate).decode().split()
    need(parents == [base], "Candidate must have the single admitted parent")
    # Compare every changed path, with no rename detection or worktree filters.
    paths = git(root, "diff-tree", "--no-ext-diff", "--no-renames", "-r", "--name-only", "-z", base, candidate)
    changed = {os.fsdecode(p) for p in paths.split(b"\0") if p}
    outside = changed - set(writes) if source_only else changed - set(writes) - {MANIFEST}
    need(not outside, f"Write outside the admitted task: {sorted(outside)}")
    fields = []
    for name in sorted(changed - {MANIFEST}):
        old, new = before.get(name), _regular(after, name)
        need(not (old and new) or old[0] == new[0], f"File mode change is not allowed: {name}")
        if pins[name]:
            need(new, f"Cannot delete a file with active bindings: {name}")
            checksum = digest(git(root, "cat-file", "blob", new[1]))
            for pointer in pins[name]:
                _set_digest(predicted, pointer, checksum)
                fields.append(pointer)
    if not source_only:
        need(bool(fields) == (MANIFEST in changed), "Missing manifest update or no matching source change")
    if not source_only and fields:
        actual = _manifest(root, after)
        need(before[MANIFEST][0] == after[MANIFEST][0], "Manifest file mode has changed")
        # Typed JSON comparison also distinguishes true/1 and 1/1.0.
        need(json.dumps(actual, sort_keys=True) == json.dumps(predicted, sort_keys=True),
             "Manifest differs from the recomputed projection")
    return predicted, {"changed_sources": sorted(changed - {MANIFEST}), "updated_fields": sorted(fields)}


def project_candidate(root, base, candidate, writes, expected):
    """Measure an immutable source-only candidate and return the full projected JSON document."""
    manifest, _ = _candidate_projection(root, base, candidate, writes, expected, source_only=True)
    return manifest


def verify_candidate(root, base, candidate, writes, expected):
    """Verify the actual final product commit against its immutable parent and authorized fields."""
    _, report = _candidate_projection(root, base, candidate, writes, expected, source_only=False)
    return report
