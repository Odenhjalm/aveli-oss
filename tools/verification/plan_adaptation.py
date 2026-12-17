"""Read-only comparison of a technical TASK_ORDER revision with its original approval.

The optional delegated_adaptation in the original feasibility block names the
objective (an existing requirement ID), eligible original consumers, technical
operations (prepare, split, rewire, retry), capabilities, write_paths (exact
paths, or a trailing slash for a directory), and numeric limits for all new
technical work. Optional replaceable_inputs maps an eligible consumer to
technical inputs whose producer may change without changing their meaning.
Required revision_path fixes the one Git path for successive proposals.

A revision carries the same envelope and an adaptation object with base_commit
(the original order seal), finding (path/sha256/quote), justification, changes and receipts.
A subsequent revision also binds its immediate predecessor by previous_sha256.
Each new task has a changes entry with operation, consumer, writes and resources.
The materialized card declares ADAPTATION_WRITES: [...]. Its inherited product
and safety conditions, real operation, future output and budget remain subject
to the responsible task's individual admission and verification.

For the read-only preview use the normal feasibility CLI with REVISED.md
--adapt-from BASE.md. At STATE 0 additionally supply the ORIGINAL approved SHA
and original --task IDs. No scope or approval is inferred from revised bytes.
The published revision must be committed before execution. Each earlier
revision is kept in Git. Its initiated tasks consume their declared resource
reservation even when a later revision does not repeat those tasks.

receipts entries name task, seal commit, files (the two path/sha256 references),
status and status_field (status or utfall). Standard receipts are discovered in
the task's own determined-task directory, including versioned attempt folders.
Use normal individual result checks to establish actual prior success. This
comparison protects their identities, bytes and disposition; it does not
execute a preparer, create a mandate, prove external evidence or bypass STOP.
Each separate run rechecks the admitted revision SHA and its card. A missing
execute pair is never evidence that a confirm/generate act has not run. Its
mode-specific record and current individual admission decide the next start.

The envelope names original consumers eligible for a separately materialized
retry. A derived preparer's ordinary repair/retry follows its existing card
and Replay Law. When that card and its consumer do not authorize a new
identity/positive edge, this comparison cannot manufacture one for the same
historical STOP. It cannot certify progress around that stop.
"""

from __future__ import annotations

from functools import lru_cache
import json
import re
from pathlib import PurePosixPath

from tools.verification.plan_feasibility import (
    Sources, card_list, digest, fields, git, names, need, order_data, safe_path,
    read_card, string, unique_object, validate_order,
)
from tools.verification.capability_router import validate_capabilities


TASKS = "actual_truth/DETERMINED_TASKS/"
OPERATIONS = {"prepare", "retry", "split", "rewire"}
STOP = re.compile(r"^(?:STOPP?|BLOCKED|DEFERRED|FAIL(?:ED)?)(?:$|[ _:.-])", re.I)


def limits(values, label):
    need(isinstance(values, dict) and values, f"Missing resource limits: {label}")
    for key, value in values.items():
        string(key, label)
        need(type(value) is int and value >= 0, f"Invalid resource limit: {label} {key}")
    return values


def envelope(plan, origin):
    grant = plan["delegated_adaptation"]
    fields(grant, ("objective", "consumers", "operations", "capabilities", "write_paths", "limits", "revision_path"),
           ("replaceable_inputs",))
    need(grant["objective"] in plan["requirements"], "Delegation lacks a bound original objective")
    ids = {task["id"] for task in plan["tasks"]}
    allowed = names(grant["consumers"], "consumers")
    need(allowed and set(allowed) <= ids, "Delegation names an unknown consumer")
    operations = names(grant["operations"], "operations")
    need(operations and set(operations) <= OPERATIONS, "Invalid technical change class")
    caps = validate_capabilities(names(grant["capabilities"], "capabilities"))
    need(all(not cap.startswith("mcp:") for cap in caps), "MCP access is paused")
    for path in names(grant["write_paths"], "write_paths"):
        safe_path(path[:-1] if path.endswith("/") else path)
    maximum = limits(grant["limits"], "limits")
    inputs = grant.get("replaceable_inputs", {})
    need(isinstance(inputs, dict) and set(inputs) <= set(allowed), "Invalid replaceable technical inputs")
    original_inputs = {(r["consumer"], r["input"]): r for r in plan["prerequisites"]}
    for task, items in inputs.items():
        for item in names(items, "replaceable_inputs"):
            row = original_inputs.get((task, item), {})
            need(row and row["disposition"] != "external" and not row.get("diagnostic"),
                 f"Replaceable input is missing or has a fixed boundary: {task}/{item}")
    revision = safe_path(grant["revision_path"])
    need(revision != origin and revision.startswith(TASKS) and revision.endswith(".md"), "Invalid revision path")
    return grant, maximum, revision


def commit_id(value):
    need(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{40}", value), "Invalid Git identity for the revision")
    return value


@lru_cache(maxsize=2048)
def blob(root, commit, name):
    commit_id(commit)
    name = safe_path(name)
    entry = git(root, "--literal-pathspecs", "ls-tree", "-z", commit, "--", name)
    header, _, path = entry.partition(b"\t")
    parts = header.split()
    need(path == name.encode() + b"\0" and len(parts) == 3 and parts[0] in {b"100644", b"100755"}
         and parts[1] == b"blob", f"Missing sealed file: {name}")
    return git(root, "cat-file", "blob", parts[2].decode("ascii"))


class OriginalSources(Sources):
    """Review the original plan at its order seal, including its then-valid evidence."""

    def __init__(self, root, candidate, seal):
        super().__init__(root, candidate)
        git(root, "merge-base", "--is-ancestor", candidate, seal)
        self.seal = seal

    def bytes(self, ref, *, card=False):
        at_seal = blob(self.root, self.seal, ref["path"])
        need(digest(at_seal) == ref["sha256"], f"Original file binding mismatch: {ref['path']}")
        if not card:
            need(at_seal == blob(self.root, self.candidate, ref["path"]), "Original source evidence mismatch")
        return at_seal


def protected_card(text):
    """An existing card may acquire technical dependency/identity fields only."""

    # bullet after a completed inline declaration can be a mandatory STOP.
    declaration = r"(?:DEPENDS_ON|FEASIBILITY_INPUTS|ADAPTATION_WRITES):"
    pattern = (r"^input\(task=[^,]+,\s*mode=[a-z]+\)[ \t]*\n?"
               + r"|^" + declaration + r"[ \t]*\[[^\n]*\][ \t]*\n?"
               + r"|^" + declaration + r"[ \t]*(?:\n[ \t]*-[ \t]+[^\n]+)+\n?")
    return re.sub(pattern, "", text, flags=re.M)



def earlier_revisions(root, base, candidate, path, current_raw, grant, delta):
    need(not git(root, "--literal-pathspecs", "log", "-1", "--format=%H", base, "--", path),
         "Original revision cannot reset existing adaptation history")
    versions = git(root, "log", "--reverse", "--full-history", "--format=%H", f"{base}..HEAD", "--", path)
    history = []
    for version in versions.decode().splitlines():
        content = blob(root, version, path)
        sha = digest(content)
        if history and history[-1][1] == sha:
            continue
        rec = order_data(content)
        amendment = rec.get("adaptation", {})
        need(rec.get("delegated_adaptation") == grant and amendment.get("base_commit") == base
             and amendment.get("previous_sha256") == (history[-1][1] if history else None),
             "Revision chain refers to a different owner decision or predecessor")
        need(sha not in {h[1] for h in history}, "Replayed an earlier plan revision")
        history.append((rec, sha, version))
    current_seal = None
    if history and history[-1][1] == digest(current_raw):
        current_seal = history.pop()[2]
    expected = history[-1][1] if history else None
    need(delta.get("previous_sha256") == expected, "Current revision lacks the most recently sealed predecessor")
    if history:
        git(root, "merge-base", "--is-ancestor", history[-1][2], candidate)
    return history, current_seal


def receipt_history(root, task_ids, end):
    """Find old paths even if unlisted, deleted, moved, or edited since sealing."""
    roots = [TASKS + task + "/" for task in sorted(task_ids)]
    output = git(root, "--literal-pathspecs", "log", "--no-renames", "--diff-filter=A", "--format=",
                 "--name-only", "-z", end, "--", *roots)
    found = {}
    for raw in output.split(b"\0"):
        path = raw.decode().strip("\n")
        if not path or PurePosixPath(path).name.lower() not in {"resultat.json", "resultat.md"}:
            continue
        name = PurePosixPath(path)
        # Evidence archives/materials within an act are not the act's own receipt.
        if "materials" in name.parts[3:] or "material" in name.parts[3:]:
            continue
        found.setdefault(str(name.parent), set()).add(path)
    records = {}
    for directory, paths in found.items():
        need(len(paths) == 2, f"Incomplete sealed receipt pair: {directory}")
        log = git(root, "--literal-pathspecs", "log", "--full-history", "--format=%H", end, "--", *sorted(paths))
        versions = log.decode().splitlines()
        need(len(versions) == 1, f"Historical receipt was rewritten: {directory}")
        seal = versions[0]
        task = PurePosixPath(directory).parts[2]
        refs = []
        record = None
        for path in sorted(paths):
            content = blob(root, seal, path)
            # Check the repository and current working bytes, even on a later
            # revision whose current inputs have legitimately changed.
            ref = {"path": path, "sha256": digest(content)}
            Sources(root, seal).bytes(ref)
            refs.append(ref)
            if path.lower().endswith(".json"):
                record = json.loads(content, object_pairs_hook=unique_object)
        need(isinstance(record, dict) and record.get("task", record.get("akt")) == task,
             f"Receipt task identity mismatch: {directory}")
        keys = [key for key in ("status", "utfall") if isinstance(record.get(key), str)]
        need(keys and len({record[k] for k in keys}) == 1, f"Ambiguous receipt status: {directory}")
        status_key = keys[0]
        records[directory] = {"task": task, "commit": seal, "files": refs,
                              "status": record[status_key], "status_field": status_key}
    return records


def verify_receipt_list(submitted, expected):
    need(isinstance(submitted, list), "Missing receipt list")
    seen = set()
    for rec in submitted:
        fields(rec, ("task", "commit", "files", "status", "status_field"))
        refs = rec["files"]
        need(isinstance(refs, list) and len(refs) == 2, "Incomplete receipt binding")
        directory = str(PurePosixPath(safe_path(refs[0]["path"])).parent)
        need(directory not in seen and directory in expected
             and {**rec, "files": sorted(refs, key=lambda x: x["path"])} == expected[directory],
             "Incorrect sealed receipt, candidate or result")
        seen.add(directory)
    need(seen == set(expected), "Previous attempt or receipt omitted")


def cap_set(card_bytes):
    return set(card_list(card_bytes.decode(), "REQUIRES_CAPABILITIES"))


def within(path, scopes):
    safe_path(path)
    protected = ("ops/", "actual_truth/contracts/", "aveli_os/", ".github/workflows/", "backend/supabase/baseline_v2_slots/")
    need(not path.startswith(protected) and path not in {
        "actual_truth/Aveli_System_Decisions.md", "actual_truth/aveli_system_manifest.json",
        "backend/supabase/baseline_v2_slots.lock.json",
        "tools/verification/plan_feasibility.py", "tools/verification/plan_adaptation.py",
        "tools/verification/plan_attempts.py", "tools/verification/plan_write_closure.py",
    }, f"Protected mutation target: {path}")
    return any(path == scope or (scope.endswith("/") and path.startswith(scope)) for scope in scopes)


def inspect_change(task, delta, grant, maximum, card, original_card):
    fields(delta, ("consumer", "operation", "writes", "resources"))
    op, target = delta["operation"], delta["consumer"]
    need(op in grant["operations"] and target in grant["consumers"], f"Change outside the delegation: {task}")
    writes = names(delta["writes"], "writes")
    need(card_list(card.decode(), "ADAPTATION_WRITES") == writes and
         all(within(path, grant["write_paths"]) for path in writes), f"Write scope exceeded: {task}")
    need(all(not p.startswith(TASKS) or p.startswith(f"{TASKS}{task}/") for p in writes),
         f"A technical task cannot change another task's card or receipt: {task}")
    costs = limits(delta["resources"], "resources")
    need(set(costs) == set(maximum) and any(costs.values()), f"Incomplete resource binding: {task}")
    caps = cap_set(card)
    need(caps <= set(grant["capabilities"]), f"Capability outside the delegation: {task}")
    # An existing external action is not a new task's privilege. Its exact


    need(all(c.startswith("local:") or c in cap_set(original_card) for c in caps)
         and all(not c.startswith(("production:", "release:", "deployment:")) for c in caps),
         f"New external or protected authority: {task}")
    if op in {"prepare", "split"}:
        need("TYPE: OWNER" in card.decode().splitlines(), f"Technical preparation requires an owner: {task}")


def equal_semantics(old_row, new_row, effective, grant):
    consumer = old_row["consumer"]
    row = {**old_row, "consumer": effective.get(consumer, consumer)}
    if "producer" in row:
        row["producer"] = effective.get(row["producer"], row["producer"])
    if row == new_row:
        return
    need(consumer in grant["consumers"] and row["disposition"] != "external" and not row.get("diagnostic")
         and all(row[k] == new_row[k] for k in ("consumer", "input", "when", "acceptance")),
         f"Fixed boundary or acceptance criteria changed: {consumer}/{row['input']}")
    if old_row.get("producer") != row.get("producer") and row["disposition"] == "produced":
        need(new_row["disposition"] == "produced" and new_row["producer"] == row["producer"]
             and {k: v for k, v in row.items() if k != "authority"}
                == {k: v for k, v in new_row.items() if k != "authority"},
             "Reassessment may change only the predecessor and evidence of its success")
    else:
        need(row["input"] in grant.get("replaceable_inputs", {}).get(consumer, [])
             and new_row["disposition"] in {"available", "produced", "unresolved"}
             and not new_row.get("diagnostic"), f"Unauthorized prerequisite replacement: {consumer}/{row['input']}")
    if row.get("authority") and new_row.get("authority"):
        need(all(row["authority"][k] == new_row["authority"][k] for k in ("path", "sha256")),
             f"Governing authority changed: {consumer}/{row['input']}")


def revision(root, order, raw, plan, origin_file, approved_sha, selected):
    origin_file = origin_file.absolute()
    origin = safe_path(origin_file.relative_to(root).as_posix())
    need(origin_file.resolve() == origin_file, "Original order path cannot be an alias")
    need(origin.startswith(TASKS) and origin.endswith(".md"), "Order source outside the task registry")
    delta = plan["adaptation"]
    fields(delta, ("base_commit", "finding", "justification", "changes", "receipts"), ("previous_sha256",))
    justification = string(delta["justification"], "justification")
    base = commit_id(delta["base_commit"])
    current = Sources(root, plan["candidate"])
    git(root, "merge-base", "--is-ancestor", base, current.candidate)
    original_raw = blob(root, base, origin)
    original = order_data(original_raw)
    need("attempt_policy" not in original and "attempt_delta" not in original,
         "Approved attempt order cannot revert to earlier revision rules")
    need("adaptation" not in original and "delegated_adaptation" in original, "Missing original delegation")
    grant, maximum, path = envelope(original, origin)
    need(path == order.relative_to(root).as_posix() and grant == plan.get("delegated_adaptation"),
         "Delegation or revision path changed or unbound")
    historical = OriginalSources(root, original["candidate"], base)
    approval = validate_order(root, original_raw, original, approved_sha, selected, source_view=historical)
    current.bytes({"path": origin, "sha256": digest(original_raw)})
    submitted = approved_sha is not None or selected is not None
    if submitted:
        head = git(root, "rev-parse", "HEAD").decode().strip()
        need(blob(root, head, path) == raw, "Seal the revision before admission")
    report = validate_order(root, raw, plan)
    for task in plan["tasks"]:
        if submitted:
            ref = task["card"]
            need(digest(blob(root, head, ref["path"])) == ref["sha256"],
                 f"Card differs from the admitted plan revision: {task['id']}")
    grants = [r["authority"] for r in plan["prerequisites"] if "authority" in r]
    grants.extend(ref for t in plan["tasks"] for ref in t.get("capability_authorities", {}).values() if ref)
    for ref in grants:
        need(digest(blob(root, base, ref["path"])) == ref["sha256"],
             f"Delegation cannot create or replace a governing source: {ref['path']}")
    for original_task in original["tasks"]:
        current.bytes(original_task["card"])
    need(original["requirements"] == plan["requirements"] and original["architecture"] == plan["architecture"],
         "Original product outcome or architectural commitment changed")
    finding = current.citation(delta["finding"])
    changes = delta["changes"]
    need(isinstance(changes, dict) and changes, "No technical change was named")
    old = {t["id"]: t for t in original["tasks"]}
    new = {t["id"]: t for t in plan["tasks"]}
    prior, current_seal = earlier_revisions(root, base, current.candidate, path, raw, grant, delta)
    historic = {}
    versions = {digest(original_raw): (original, base)}
    if current_seal:
        versions[digest(raw)] = (plan, current_seal)
    for record, sha, seal in prior:
        need(record["requirements"] == original["requirements"] and
             record["architecture"] == original["architecture"], "Original assignment changed in revision history")
        view = OriginalSources(root, record["candidate"], seal)
        validate_order(root, blob(root, seal, path), record, source_view=view)
        versions[sha] = (record, seal)
        historic.update(record["adaptation"]["changes"])
    known_ids = set(old) | set(changes) | set(historic)
    at_candidate = receipt_history(root, known_ids, current.candidate)
    verify_receipt_list(delta["receipts"], at_candidate)
    head_records = receipt_history(root, known_ids, "HEAD")
    successes, stopped, attempts = set(), set(), {}
    completed_prefixes = []
    debits = dict.fromkeys(maximum, 0)
    initiated = {}
    for directory, receipt in head_records.items():
        task = receipt["task"]
        signature = next(ref for ref in receipt["files"] if ref["path"].lower().endswith(".json"))
        record = json.loads(blob(root, receipt["commit"], signature["path"]), object_pairs_hook=unique_object)
        issued_version = versions.get(record.get("order_sha256"))
        need(issued_version is not None, f"Receipt lacks a binding to the admitted order version: {task}")
        issued, order_seal = issued_version
        parent = git(root, "rev-parse", receipt["commit"] + "^").decode().strip()
        need(record.get("candidate_commit") == parent, f"Receipt lacks the measured predecessor candidate: {task}")
        git(root, "merge-base", "--is-ancestor", order_seal, parent)
        issued_task = next((t for t in issued["tasks"] if t["id"] == task), None)
        need(issued_task, f"Receipt refers to a task outside the sealed order: {task}")
        if receipt["status"] == "PASS":
            successes.add(task)
            observed_order = [t["id"] for t in issued["tasks"]]
            completed_prefixes.append(observed_order[:observed_order.index(task) + 1])
        else:
            stopped.add(task)
        attempts[task] = attempts.get(task, 0) + 1
        spec = issued.get("adaptation", {}).get("changes", {}).get(task)
        if spec:
            parent_card = historical.bytes(old[spec["consumer"]]["card"], card=True)
            this_card = blob(root, order_seal, issued_task["card"]["path"])
            need(digest(this_card) == issued_task["card"]["sha256"], f"Previously started card is unbound: {task}")
            inspect_change(task, spec, grant, maximum, this_card, parent_card)
            if task in initiated:
                need(initiated[task] == (spec, issued_task), f"Historical authority changed for a started task: {task}")
            initiated[task] = (spec, issued_task)
            for key, amount in limits(spec["resources"], "resources").items():
                need(key in maximum, f"Historical resource outside the mandate: {key}")
                debits[key] += amount
        if directory not in at_candidate and receipt["status"] != "PASS":
            raise ValueError(f"A new stop requires reassessment using its sealed evidence: {task}")
    old_scope = approval["approved_tasks"] if submitted else approval["feasible_tasks"] + approval["conditional_tasks"]
    changed_ids = set(changes)
    need(all(i in new for i in changes) and set(new) - set(old) <= changed_ids, "Unreported task change")
    replacements = {}
    for task_id, spec in changes.items():
        target = spec["consumer"]
        need(target in old_scope and target in grant["consumers"], f"Missing original mandate: {target}")
        original_card = historical.bytes(old[target]["card"], card=True)
        changed_card = current.bytes(new[task_id]["card"], card=True)
        inspect_change(task_id, spec, grant, maximum, changed_card, original_card)
        need(not submitted or changed_card == blob(root, head, new[task_id]["card"]["path"]),
             f"Technical card differs from the admitted revision: {task_id}")
        need(set(new[task_id]["requirements"]) <= set(old[target]["requirements"]),
             f"New task expands product scope: {task_id}")
        op = spec["operation"]
        if op == "rewire":
            need(task_id == target and task_id in old, "Dependency changes must apply to the existing consumer")
        if op in {"prepare", "split"}:
            actual = read_card(current, new[task_id])
            need(actual["mode"] == "execute", f"Incorrect execution mode for technical preparation: {task_id}")
        if op == "retry":
            failed = [r for r in at_candidate.values() if r["task"] == target and STOP.match(r["status"])]
            cited_stop = [r for r in failed if delta["finding"]["path"] in [file["path"] for file in r["files"]]
                          or r["commit"] in finding]
            need(len(cited_stop) == 1, f"Finding lacks a unique sealed stop: {target}")
            need(failed and target in stopped and target not in successes and task_id not in old and target not in replacements,
                 "Retest lacks an unchanged authorized stop")
            replacements[target] = task_id
        if task_id in old:
            need(task_id == target and op == "rewire" and task_id not in attempts, "Task already started or incorrectly replaced")
    need(any(name in finding for name in set(grant["consumers"]) | {
        r["input"] for r in original["prerequisites"] if r["consumer"] in grant["consumers"]}),
        "Finding is not bound to the affected task or prerequisite")
    need(set(old) - set(new) == set(replacements), "Original task omitted without an authorized retest")
    mapped = [replacements.get(i, i) for i in old]
    need([i for i in new if i in mapped] == mapped, "Original order or fixed boundary has moved")
    active = {replacements.get(i, i) for i in old_scope}
    effective_ids = [i for i in new if i in active or i in set(changes) - set(old)]
    feasible_or_conditional = report["feasible_tasks"] + report["conditional_tasks"]
    need(effective_ids == feasible_or_conditional[:len(effective_ids)]
         and plan["through"] == replacements.get(original["through"], original["through"])
         and plan.get("conditional_through") == replacements.get(original.get("conditional_through"),
                                                                 original.get("conditional_through")),
         "Revision changes the approved boundary")
    rows = {(r["consumer"], r["input"]): r for r in plan["prerequisites"]}
    original_rows = {(r["consumer"], r["input"]): r for r in original["prerequisites"]}
    for (consumer, item), row in original_rows.items():
        target = replacements.get(consumer, consumer)
        need((target, item) in rows, f"Original input dependency removed: {consumer}/{item}")
        if consumer in successes:
            need(row == rows[target, item], f"Evidence changed for an already completed task: {consumer}")
        equal_semantics(row, rows[target, item], replacements, grant)
    for task_id, orig in old.items():
        effective = replacements.get(task_id, task_id)
        revised = new[effective]
        if orig == revised and task_id not in grant["consumers"]:
            continue
        need(orig["requirements"] == revised["requirements"] and
             all(orig.get(k) == revised.get(k) for k in ("mode", "capability_inputs", "capability_authorities")),
             f"Requirements or permissions changed: {task_id}")
        if orig["card"] == revised["card"] and orig.get("inputs") == revised.get("inputs"):
            continue
        before = read_card(historical, orig)
        after = read_card(current, revised)
        need(before["type"] == after["type"] and before["mode"] == after["mode"],
             f"Type or execution mode changed: {task_id}")
        need(task_id in grant["consumers"] and task_id not in successes, "Protected or completed card changed")
        old_code = historical.bytes(orig["card"], card=True).decode()
        new_code = current.bytes(revised["card"], card=True).decode()
        if effective != task_id:
            new_code = re.sub(r"(?<![\w-])" + re.escape(effective) + r"(?![\w-])", task_id, new_code)
        need(protected_card(old_code) == protected_card(new_code), f"Original business rule changed: {task_id}")
        if orig["card"] != revised["card"]:
            need(orig["card"]["path"] != revised["card"]["path"], "Preserve the original cards at their own paths")
            current.bytes(orig["card"])
    # Every new preparer is connected to its delegated target. Walk upstream
    # through produced edges to cover a technical decomposition with several stages.
    def predecessors(task):
        direct = {r["producer"] for r in rows.values() if r["consumer"] == task and r["disposition"] == "produced"}
        return direct.union(*(predecessors(dep) for dep in direct))

    for task_id, spec in changes.items():
        if spec["operation"] == "retry":
            # A stopped run never supplies its own repair. The current order
            # binds either a positively verifiable new repair edge, or an observed
            # repair receipt introduced strictly after its cited stop.
            preparers = {tid for tid, change in changes.items() if change["consumer"] == spec["consumer"]
                         and change["operation"] in {"prepare", "split"}}
            repair_edge = any(r.get("producer") in preparers and r["consumer"] == task_id
                              and r["input"] in finding and not r.get("diagnostic") for r in rows.values())
            evidenced = False
            for row in rows.values():
                if (row["consumer"] != task_id or row["disposition"] != "available"
                        or row.get("diagnostic") or row["input"] not in finding):
                    continue
                prev = original_rows.get((spec["consumer"], row["input"]))
                if prev and prev.get("evidence") == row.get("evidence"):
                    continue
                source = row["evidence"]["path"]
                for receipt in at_candidate.values():
                    if receipt["task"] == spec["consumer"] and STOP.match(receipt["status"]):
                        versions = git(root, "log", "-1", "--format=%H", f"{receipt['commit']}..{current.candidate}",
                                       "--", source).decode().strip()
                        if versions:
                            evidenced = True
            need(repair_edge or evidenced, f"Retest lacks evidence of a successful repair or fresh inputs: {task_id}")
        if spec["operation"] in {"prepare", "split"}:
            target = replacements.get(spec["consumer"], spec["consumer"])
            need(task_id in predecessors(target), f"Technical task has no actual consumer: {task_id}")
        for row in rows.values():
            if row.get("producer") == task_id and "write_path" in row:
                need(row["write_path"] in spec["writes"], f"Undeclared technical write: {task_id}")
    spent = dict(debits)
    for task_id, (issued_spec, issued_task) in initiated.items():
        current.bytes(issued_task["card"])
        if task_id in new:
            need(changes.get(task_id) == issued_spec and new[task_id] == issued_task,
                 f"Previously started technical task changed: {task_id}")
    for task_id, spec in changes.items():
        if task_id not in initiated:
            for unit in maximum:
                spent[unit] += spec["resources"][unit]
    need(all(spent[k] <= maximum[k] for k in spent), "Cumulative delegated resource limit exceeded")
    unresolved_stops = stopped.difference(replacements)
    need(not unresolved_stops, f"Unresolved stop or ambiguous result: {sorted(unresolved_stops)}")
    for passed in completed_prefixes:
        need(effective_ids[:len(passed)] == passed, "New task placed before an already crossed boundary")
    report.update(approval_binding="DELEGATED" if submitted else "DELEGATION_PREVIEW",
                  original_order_sha256=digest(original_raw), original_approved_tasks=selected if submitted else [],
                  approved_tasks=effective_ids if submitted else [],
                  protected_successes=sorted(successes), protected_stops=sorted(stopped),
                  resource_reservations=spent, previously_consumed_reservations=debits,
                  technical_changes=sorted(changes), justification=justification,
                  admitted_revision_commit=current_seal, admitted_revision_path=path,
                  remaining_admission_checks=[task_id for task_id in effective_ids if task_id not in successes])
    return report
