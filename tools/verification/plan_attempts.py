"""Prospective v2 admission through plan_feasibility, without executing an actor.

The original attempt_policy fixes the common Git repository, authority branch,
logical contracts, methods and resource pools. An attempt_delta adds individual
producer edges or selects a new authorized method. The unchanged cards plus
these overlays form the effective order returned by ordinary generation/STATE 0.
Only --reserve writes: a single conditional update of a per-order Git ref, in
the same transaction as verification of the designated execution branch.
Each task records its own work and the evidence required by its execution mode.

The attempt_policy binds git_common_dir, authority_ref, methods, profiles,
allocations and independent pool pairs. Every profile binds its root, method,
read/write footprint, environment, rollback, resource pool/cost, issuer,
acceptance, output, immutable expected reference, stop scope and write_closure.
Expected bytes may instead be compared by explicitly selected JSON pointers
in expected.fields. Optional derived_reads/derived_writes constrain a root.
An optional refresh in a delta replaces the observation and subject of an
explicitly replaceable available input after independent remeasurement.
The serial start point is returned as next_task.

Use --attempt-status with the original approval hash and selected IDs. Supply
--reserve ID --expect-reservation <reservation_head> and --use P=P#N once per
producer. For retry also supply --after ID#N --observation <prior-result>.
The actor must use the returned reservation, order SHA, card and candidate.
A lost worker keeps its reservation: recover the observed outcome for exactly
that attempt through its authorized evidence path. A new name cannot free it.
For live bindings, --project-manifest <source-only-commit> --reservation SHA
emits the exact manifest to include with those sources in one final candidate.

An execute actor seals only RESULTAT.md and resultat.json as a direct child
of the product candidate in actual_truth/DETERMINED_TASKS/ID/attempts/N/.
JSON binds task, attempt, status, issuer, observed environment, acceptance,
reservation, order_sha256, card_sha256 and candidate_commit. PASS needs subject_sha256; STOP needs an
observation. A separate authorized enclosing actor may preserve an already
observed confirm/generate result in observation.json, with mode and, for
generate, the materialized artifact path. The read-only actor creates no
receipt. Re-open the exact positive occurrence, candidate and current output
at the receiving task. A separate local clone can replay receipts with the
original refs/aveli/attempts/<order-sha> ref; it cannot start by importing it.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
import re

from tools.verification.plan_feasibility import (
    Sources,
    card_list,
    digest,
    fields,
    git,
    mentions,
    names,
    need,
    observation,
    order_data,
    read_card,
    safe_path,
    string,
    unique_object,
    validate_order,
)
from tools.verification.plan_adaptation import (
    OriginalSources,
    TASKS,
    blob,
    commit_id,
    envelope,
    limits,
    within,
)

ZERO = "0" * 40
MANIFEST = "actual_truth/aveli_system_manifest.json"


def encoded(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def tree(root, commit):
    return git(root, "rev-parse", commit + "^{tree}").decode().strip()


def head_of(root, ref):
    found = git(root, "for-each-ref", "--format=%(refname) %(objectname)", ref).decode().splitlines()
    return next((line.split()[1] for line in found if line.split()[0] == ref), ZERO)


def sealed(root, path, head, *, optional=False):
    versions = (
        git(root, "--literal-pathspecs", "log", "--full-history", "--format=%H", head, "--", path)
        .decode()
        .splitlines()
    )
    if optional and not versions:
        return None
    need(len(versions) == 1, f"Source lacks a unique unchanged seal: {path}")
    return versions[0]


def authority(policy, grant):
    fields(
        policy, ("version", "git_common_dir", "authority_ref", "methods", "profiles", "independent", "allocations")
    )
    need(type(policy["version"]) is int and policy["version"] == 2, "Unknown attempt version")
    site = Path(string(policy["git_common_dir"], "git_common_dir"))
    need(site.is_absolute() and str(site.resolve()) == str(site), "Invalid authoritative execution location")
    branch = string(policy["authority_ref"], "authority_ref")
    need(re.fullmatch(r"refs/heads/[\w./-]+", branch) and ".." not in branch, "Invalid execution branch")
    need(names(policy["methods"], "methods"), "Empty method set")
    need(isinstance(policy["profiles"], dict) and policy["profiles"], "Missing logical tasks")
    pools = policy["allocations"]
    need(isinstance(pools, dict) and pools, "Missing resource allocations")
    for value in pools.values():
        need(set(limits(value, "allocations")) == set(grant["limits"]), "Incomplete resource allocation")
    for key, maximum in grant["limits"].items():
        need(sum(v[key] for v in pools.values()) <= maximum, "Shared resources exceed the original mandate")
    need(isinstance(policy["independent"], list), "Invalid branch scope")
    seen = set()
    for pair in policy["independent"]:
        need(len(names(pair, "independent")) == 2 and set(pair) <= set(pools), "Invalid independent resource allocations")
        key = frozenset(pair)
        need(key not in seen, "Duplicate branch scope")
        seen.add(key)


def source_paths(obj):
    if isinstance(obj, dict):
        if {"path", "sha256"} <= obj.keys():
            yield obj["path"]
        for child in obj.values():
            yield from source_paths(child)
    elif isinstance(obj, list):
        for child in obj:
            yield from source_paths(child)


def profile_check(root, original, policy, task, profile, source, base, protected):
    from tools.verification.plan_write_closure import check_plan

    fields(
        profile,
        (
            "root",
            "method",
            "writes",
            "reads",
            "environment",
            "rollback",
            "budget_pool",
            "resources",
            "issuer",
            "acceptance",
            "output",
            "expected",
            "stop_scope",
            "write_closure",
        ),
        ("derived_writes", "derived_reads", "methods", "verifier", "observer"),
    )
    grant = original["delegated_adaptation"]
    root_id = profile["root"]
    original_profiles = policy["profiles"]
    need(root_id in original_profiles and original_profiles[root_id]["root"] == root_id, "Unknown logical root")
    root_profile = original_profiles[root_id]
    methods = names(profile.get("methods", root_profile.get("methods", policy["methods"])), "methods")
    need(
        set(methods) <= set(root_profile.get("methods", policy["methods"])) <= set(policy["methods"])
        and profile["method"] in methods,
        "Method outside owner approval",
    )
    need(profile["stop_scope"] in {"local", "order"}, "Unknown stop scope")
    for key in ("issuer", "acceptance", "environment", "rollback"):
        string(profile[key], key)
    pool = profile["budget_pool"]
    need(pool in policy["allocations"], "Unknown resource allocation")
    cost = limits(profile["resources"], "resources")
    need(
        set(cost) == set(grant["limits"])
        and any(cost.values())
        and all(cost[k] <= policy["allocations"][pool][k] for k in cost),
        "Invalid attempt reservation",
    )
    card = read_card(source, task)
    need(
        mentions(card["text"], profile["issuer"]) and profile["acceptance"] in card["text"],
        f"Unbound issuer or acceptance criteria: {task['id']}",
    )
    writes = names(profile["writes"], "writes")
    reads = names(profile["reads"], "reads")
    if task["id"] not in original_profiles or re.search(r"^ADAPTATION_WRITES:", card["text"], re.M):
        need(
            set(card_list(card["text"], "ADAPTATION_WRITES")) == set(writes),
            "Card write scope differs from the attempt mandate",
        )
    for path in reads:
        safe_path(path)
    need(
        all(within(p, grant["write_paths"]) and p not in protected and mentions(card["text"], p) for p in writes),
        f"Technical task cannot write to this target: {task['id']}",
    )
    need(set(card["grants"]) <= set(grant["capabilities"]), "Capability outside original scope")
    need(card["mode"] == "execute" or not writes, "Write in read-only mode")
    output = safe_path(profile["output"])
    need(output in writes or output in reads, "Undeclared measurement subject")
    ref = profile["expected"]
    fields(ref, ("path", "sha256"), ("fields",))
    if "fields" in ref:
        need(names(ref["fields"], "expected.fields"), "Empty condition projection")
        sample = json.loads(blob(root, base, ref["path"]), object_pairs_hook=unique_object)
        for selector in ref["fields"]:
            observation(sample, selector)
    for path in names(profile.get("derived_writes", []), "derived_writes"):
        need(within(path.rstrip("/"), grant["write_paths"]), "Write scope outside the original approval")
    for path in names(profile.get("derived_reads", []), "derived_reads"):
        safe_path(path.rstrip("/"))
    need(
        ref["path"] not in writes and digest(blob(root, base, ref["path"])) == ref["sha256"],
        "Unbound independent comparison data",
    )
    source.bytes({"path": ref["path"], "sha256": ref["sha256"]})
    if "verifier" in profile:
        verifier = profile["verifier"]
        fields(verifier, ("path", "sha256"))
        need(digest(blob(root, base, verifier["path"])) == verifier["sha256"], "Unknown verification version")
        source.bytes(verifier)
    if card["mode"] != "execute":
        observer = profile.get("observer")
        need(isinstance(observer, dict), "Read-only attempt evidence lacks an approved observer")
        norm = source.citation(observer, authority=True)
        need(
            digest(blob(root, base, observer["path"])) == observer["sha256"]
            and mentions(norm, task["id"])
            and mentions(norm, profile["issuer"])
            and mentions(norm, profile["acceptance"]),
            "Observation rule lacks a canonical source",
        )
    if task["id"] not in original_profiles:
        need(
            root_id in grant["consumers"] and card["type"] == "OWNER" and card["mode"] == "execute",
            "Added preparation requires a delegated OWNER",
        )
        need(
            "fields" not in ref or ref == root_profile["expected"],
            "Derived task lacks an approved success condition for the field",
        )
        delegated = set(grant["consumers"]) & set(original_profiles)
        root_writes = root_profile.get(
            "derived_writes", grant["write_paths"] if delegated == {root_id} else root_profile["writes"]
        )
        permitted_reads = root_profile.get("derived_reads", root_profile["reads"])

        def covered(path, scopes):
            return any(path == s or (s.endswith("/") and path.startswith(s)) for s in scopes)

        sibling_writes = {
            path for tid, sibling in original_profiles.items() if tid != root_id for path in sibling["writes"]
        }
        need(not (sibling_writes & set(writes)), "Derived task writes a product owned by another logical task")
        need(all(cost[k] <= root_profile["resources"][k] for k in cost), "Derived attempt exceeds the root attempt limit")
        need(
            not any(k in profile for k in ("derived_writes", "derived_reads"))
            and all(covered(p, root_writes) for p in writes),
            "Derived write exceeds the responsible root's mandate",
        )
        need(
            all(covered(p, permitted_reads) or covered(p, root_writes) for p in reads)
            and (ref["path"] in root_profile["reads"] or ref == root_profile["expected"]),
            "Derived task expands read scope",
        )
        need(
            all(profile[k] == root_profile[k] for k in ("issuer", "environment", "rollback", "budget_pool"))
            and (root_profile["stop_scope"] != "order" or profile["stop_scope"] == "order"),
            "Derived task expands root authority",
        )
        need(
            set(task["requirements"])
            <= set(next(t for t in original["tasks"] if t["id"] == root_id)["requirements"]),
            "Product assignment changed",
        )
        need(
            set(card["grants"])
            <= set(read_card(source, next(t for t in original["tasks"] if t["id"] == root_id))["grants"]),
            "Derived task expands root capabilities",
        )
    check_plan(root, source.candidate, writes, profile["write_closure"])


def check_graph(root, state, source):
    plan = state["plan"]
    profiles = state["profiles"]
    protected = set(source_paths(plan)) | {state["origin"], state["path"], MANIFEST}
    protected.update(source_paths(profiles))
    for task in plan["tasks"]:
        if task["id"] in profiles:
            profile_check(
                root,
                state["original"],
                state["policy"],
                task,
                profiles[task["id"]],
                source,
                state["base"],
                protected,
            )
    for row in plan["prerequisites"]:
        if row["disposition"] != "produced" or row["producer"] not in profiles:
            continue
        producer = profiles[row["producer"]]
        need(
            row["acceptance"] == producer["acceptance"]
            and ("write_path" not in row or row["write_path"] == producer["output"]),
            "Producer attempt does not establish consumer acceptance",
        )
    for left, right in state["policy"]["independent"]:
        for a in (p for p in profiles.values() if p["budget_pool"] == left):
            for b in (p for p in profiles.values() if p["budget_pool"] == right):
                need(
                    a["environment"] != b["environment"]
                    and a["rollback"] != b["rollback"]
                    and not set(a["writes"]).intersection(b["writes"] + b["reads"])
                    and not set(b["writes"]).intersection(a["reads"])
                    and not set(b["reads"]).intersection(a["reads"]),
                    "Branches share work data, writes, environment or recovery",
                )
    return validate_order(root, state["raw"], plan, source_view=source, technical_edges=state["edges"])


def apply_delta(root, state, change, candidate, source):
    fields(
        change,
        ("base_commit", "previous_sha256", "finding", "justification", "alternatives", "add", "methods"),
        ("refresh",),
    )
    need(
        change["base_commit"] == state["base"] and change["previous_sha256"] == state.get("previous"),
        "Broken predecessor or forked order revision",
    )
    source.citation(change["finding"])
    string(change["justification"], "justification")
    need(names(change["alternatives"], "alternatives"), "Missing technical alternatives")
    add, methods = change["add"], change["methods"]
    refresh = change.get("refresh", [])
    need(
        isinstance(add, list)
        and isinstance(methods, dict)
        and isinstance(refresh, list)
        and (add or methods or refresh),
        "No effective change",
    )
    plan, profiles = state["plan"], state["profiles"]
    grant = state["original"]["delegated_adaptation"]
    for item in refresh:
        fields(item, ("consumer", "input", "subject", "evidence"))
        tid, name = item["consumer"], item["input"]
        need(
            tid in grant["consumers"] and name in grant.get("replaceable_inputs", {}).get(tid, []),
            "New input observation outside delegation",
        )
        row = next((r for r in plan["prerequisites"] if (r["consumer"], r["input"]) == (tid, name)), None)
        need(
            row
            and row["disposition"] == "available"
            and not row.get("diagnostic")
            and row["subject"]["path"] == item["subject"]["path"]
            and row["evidence"]["path"] == item["evidence"]["path"]
            and row["subject"]["sha256"] != item["subject"]["sha256"]
            and row["evidence"]["sha256"] != item["evidence"]["sha256"]
            and {k: v for k, v in row["evidence"].items() if k != "sha256"}
            == {k: v for k, v in item["evidence"].items() if k != "sha256"},
            "Change to verified input or issuer lacks evidence",
        )
        row.update(subject=item["subject"], evidence=item["evidence"])
    for entry in add:
        fields(entry, ("consumer", "task", "profile", "edge"))
        target, task, profile, edge = entry["consumer"], entry["task"], entry["profile"], entry["edge"]
        task_id = task["id"]
        need(
            target in profiles
            and profiles[target]["root"] in grant["consumers"]
            and profile["root"] == profiles[target]["root"]
            and task_id not in {t["id"] for t in plan["tasks"]},
            "Root changed, consumer unknown or new identity missing",
        )
        need(
            "prepare" in grant["operations"]
            and edge["consumer"] == target
            and edge["producer"] == task_id
            and edge["disposition"] == "produced"
            and edge["acceptance"] == profile["acceptance"]
            and not edge.get("diagnostic"),
            "Unauthorized technical dependency",
        )
        if "write_path" in edge:
            need(
                edge["write_path"] == profile["output"] and edge["write_path"] in profile["writes"],
                "Incorrect technical measurement subject",
            )
        ref = edge["authority"]
        need(digest(blob(root, state["base"], ref["path"])) == ref["sha256"], "Derived dependency creates its own governing source")
        idx = next(i for i, t in enumerate(plan["tasks"]) if t["id"] == target)
        plan["tasks"].insert(idx, task)
        plan["prerequisites"].append(edge)
        profiles[task_id] = profile
        state["edges"].append(edge)
        state["causes"][task_id] = (target, change["finding"])
    for task_id, method in methods.items():
        need(
            task_id in profiles
            and profiles[task_id]["root"] in grant["consumers"]
            and "retry" in grant["operations"]
            and method in state["policy"]["methods"]
            and profiles[task_id]["method"] != method,
            "Method change lacks evidence or repeats a technical method",
        )
        profiles[task_id]["method"] = method
        state["findings"][task_id] = change["finding"]
    plan["candidate"] = candidate
    state["previous"] = state["sha"]


def load_order(root, order, raw, submitted, approved, selected, origin_file):
    is_delta = "attempt_delta" in submitted
    need(is_delta == (origin_file is not None), "Attempt revision requires its fixed original order")
    head = git(root, "rev-parse", "HEAD").decode().strip()
    origin_file = (root / origin_file).absolute() if is_delta else order
    need(origin_file.resolve() == origin_file, "Order alias is not allowed")
    origin = safe_path(origin_file.relative_to(root).as_posix())
    base_raw = origin_file.read_bytes()
    original = order_data(base_raw)
    need(
        "attempt_policy" in original and "adaptation" not in original and "attempt_delta" not in original,
        "Missing original order approved in advance",
    )
    granted, _, path = envelope(original, origin)
    policy = original["attempt_policy"]
    authority(policy, granted)
    base = sealed(root, origin, head, optional=not is_delta and not approved)
    if base:
        need(blob(root, base, origin) == base_raw, "Original order changed")
    else:
        base = original["candidate"]
    approval_source = (
        OriginalSources(root, original["candidate"], base)
        if approved or is_delta
        else Sources(root, original["candidate"])
    )
    initial = validate_order(root, base_raw, original, approved, selected, source_view=approval_source)
    allowed = initial["approved_tasks"] if approved else initial["feasible_tasks"] + initial["conditional_tasks"]
    profiles = policy["profiles"]
    all_ids = {t["id"] for t in original["tasks"]}
    need(
        set(profiles) <= all_ids and set(initial["feasible_tasks"]) <= set(profiles),
        "Missing or unknown original profile",
    )
    need(all(v["root"] == k for k, v in profiles.items()), "Incorrect root for original logical task")
    st = {
        "original": original,
        "origin": origin,
        "base": base,
        "base_sha": digest(base_raw),
        "policy": policy,
        "path": path,
        "plan": copy.deepcopy(original),
        "profiles": copy.deepcopy(profiles),
        "edges": [],
        "raw": base_raw,
        "sha": digest(base_raw),
        "causes": {},
        "findings": {},
    }
    report = check_graph(root, st, approval_source)
    history = (
        git(root, "--literal-pathspecs", "log", "--full-history", "--reverse", "--format=%H", head, "--", path)
        .decode()
        .splitlines()
    )
    expected = order.relative_to(root).as_posix()
    need(not is_delta or expected == path, "Revision outside approved path")
    need(is_delta or not history or not approved, "A later revision exists for the original order submitted for admission")
    entries = []
    for seal in history:
        git(root, "merge-base", "--is-ancestor", base, seal)
        data = blob(root, seal, path)
        if not entries or data != entries[-1][0]:
            entries.append((data, seal))
    if is_delta and (not entries or entries[-1][0] != raw):
        need(not approved, "Exact revision bytes are not sealed")
        entries.append((raw, None))
    elif not is_delta:
        entries = []
    prior_seal = base
    st["deltas"] = []
    snapshots = {}

    def snapshot(seal):
        snapshots[st["sha"]] = {
            "seal": seal,
            "profiles": copy.deepcopy(st["profiles"]),
            "plan": copy.deepcopy(st["plan"]),
            "causes": copy.deepcopy(st["causes"]),
            "findings": dict(st["findings"]),
            "allowed": [
                t["id"]
                for t in st["plan"]["tasks"]
                if t["id"] in allowed or (t["id"] in st["causes"] and st["profiles"][t["id"]]["root"] in allowed)
            ],
            "maximum_feasible_tasks": list(report["maximum_feasible_tasks"]),
        }

    versions = {st["sha"]: base}
    snapshot(base)
    for data, seal in entries:
        delta = order_data(data)
        candidate = commit_id(delta["candidate"])
        git(root, "merge-base", "--is-ancestor", prior_seal, candidate)
        if seal:
            git(root, "merge-base", "--is-ancestor", candidate, seal)
        source = OriginalSources(root, candidate, seal) if seal else Sources(root, candidate)
        st.update(raw=data, sha=digest(data))
        need(st["sha"] not in versions, "Replayed order revision")
        apply_delta(root, st, delta["attempt_delta"], candidate, source)
        st["deltas"].append((candidate, delta["attempt_delta"]))
        report = check_graph(root, st, source)
        if seal:
            prior_seal = seal
            versions[st["sha"]] = seal
            snapshot(seal)
    if approved:
        # Ordinary STATE 0 checks present bytes as well as immutable historical intake.
        report = check_graph(root, st, Sources(root, head))
    chosen = [
        t["id"]
        for t in st["plan"]["tasks"]
        if t["id"] in allowed or (t["id"] in st["causes"] and st["profiles"][t["id"]]["root"] in allowed)
    ]
    effective = copy.deepcopy(st["plan"])
    effective["attempt_policy"]["profiles"] = st["profiles"]
    effective["technical_edges"] = st["edges"]
    report.update(
        approval_binding=("DELEGATED" if is_delta else "MATCH") if approved else "NOT_CHECKED",
        approved_tasks=chosen if approved else [],
        original_order_sha256=st["base_sha"],
        order_sha256=st["sha"],
        effective_order=effective,
        effective_profiles=st["profiles"],
        effective_order_sha256=digest(encoded(effective)),
        original_approved_tasks=selected or [],
    )
    st.update(head=head, versions=versions, snapshots=snapshots, allowed=chosen, selected=selected)
    return st, report


def ledger(root, ref, st):
    tip = head_of(root, ref)
    bound_scope = st.get("selected")
    records, seen = [], set()
    current = tip
    while current != ZERO:
        need(current not in seen, "Cyclic attempt history")
        seen.add(current)
        data = json.loads(git(root, "show", "-s", "--format=%B", current), object_pairs_hook=unique_object)
        fields(
            data,
            (
                "version",
                "original",
                "original_approved_tasks",
                "order_sha256",
                "previous",
                "attempt",
                "task",
                "candidate_commit",
                "candidate_tree",
                "card_sha256",
                "method",
                "uses",
                "after",
                "signature",
            ),
        )
        need(data["version"] == 2 and data["original"] == st["base_sha"], "Reservation belongs to another owner decision")
        submitted_scope = names(data["original_approved_tasks"], "original_approved_tasks")
        if bound_scope is None:
            bound_scope = submitted_scope
        need(submitted_scope == bound_scope, "Previously reserved owner scope has changed")
        candidate = commit_id(data["candidate_commit"])
        previous = commit_id(data["previous"])
        parents = git(root, "show", "-s", "--format=%P", current).decode().split()
        need(
            parents == ([previous, candidate] if previous != ZERO else [candidate]),
            "Incorrect parent in attempt history",
        )
        git(root, "merge-base", "--is-ancestor", candidate, st["head"])
        need(data["candidate_tree"] == tree(root, candidate), "Original attempt tree mismatch")
        snapshot = st["snapshots"].get(data["order_sha256"])
        need(snapshot and data["task"] in snapshot["profiles"], "Invalid order or task version in attempt history")
        git(root, "merge-base", "--is-ancestor", snapshot["seal"], candidate)
        profile = snapshot["profiles"][data["task"]]
        card = next(t["card"] for t in snapshot["plan"]["tasks"] if t["id"] == data["task"])
        need(
            data["card_sha256"] == card["sha256"] and data["method"] == profile["method"],
            "Attempt card or method mismatch",
        )
        records.append(dict(data, reservation=current, profile=profile))
        current = previous
    records.reverse()
    counts = {}
    for rec in records:
        task = rec["task"]
        counts[task] = counts.get(task, 0) + 1
        need(rec["attempt"] == f"{task}#{counts[task]}", "Broken sequence of logical attempts")
    return tip, records


def result_path(rec):
    number = int(rec["attempt"].rsplit("#", 1)[1])
    return f"{TASKS}{rec['task']}/attempts/{number}"


def changes(root, start, end):
    return set(git(root, "diff", "--name-only", "--no-renames", "-z", start, end).decode().split("\0")) - {""}


def outcome(root, st, rec, mode):
    from tools.verification.plan_write_closure import verify_candidate

    directory = result_path(rec)
    js, md = directory + "/resultat.json", directory + "/RESULTAT.md"
    if mode != "execute":


        js = directory + "/observation.json"
    seal = sealed(root, js, st["head"], optional=True)
    if not seal:
        if mode == "execute":
            need(not sealed(root, md, st["head"], optional=True), "Incompletely sealed attempt")
        return {"status": "RESERVED"}
    required = {js}
    if mode == "execute":
        need(sealed(root, md, st["head"]) == seal, "Receipt components have different origins")
        required.add(md)
    else:
        need(
            not sealed(root, md, st["head"], optional=True)
            and not sealed(root, directory + "/resultat.json", st["head"], optional=True),
            "Read-only task cannot produce an execution receipt pair",
        )
    parents = git(root, "show", "-s", "--format=%P", seal).decode().split()
    need(
        len(parents) == 1 and changes(root, parents[0], seal) == required, "Attempt evidence lacks its own seal"
    )
    parent = parents[0]
    content = {}
    for path in required:
        raw = blob(root, seal, path)
        Sources(root, st["head"]).bytes({"path": path, "sha256": digest(raw)})
        content[path] = raw
    record = json.loads(content[js], object_pairs_hook=unique_object)
    fields(
        record,
        (
            "task",
            "attempt",
            "status",
            "issuer",
            "acceptance",
            "environment",
            "order_sha256",
            "reservation",
            "card_sha256",
            "candidate_commit",
        ),
        ("subject_sha256", "observation", "candidate_tree", "mode", "artifact", "measurements"),
    )
    profile = rec["profile"]
    need(
        all(record[key] == rec[key] for key in ("task", "attempt", "order_sha256", "reservation", "card_sha256"))
        and record["issuer"] == profile["issuer"]
        and record["acceptance"] == profile["acceptance"]
        and record["candidate_commit"] == parent,
        "Attempt identity, issuer, candidate or contract mismatch",
    )
    need(record["environment"] == profile["environment"], "Incorrect environment in attempt evidence")
    if mode != "execute":
        need(record.get("mode") == mode, "Incorrect observation mode")
        if mode == "generate":
            artifact = record.get("artifact")
            need(artifact == profile["output"], "Required generated evidence missing")
    if "candidate_tree" in record:
        need(record["candidate_tree"] == tree(root, parent), "Incorrect tree in attempt evidence")
    if mode == "generate" and parent != rec["candidate_commit"]:
        output = profile["output"]
        need(
            output.startswith(TASKS)
            and output.endswith(".md")
            and output not in set(source_paths(st["original"]))
            and output not in {st["origin"], st["path"]}
            and output in st["original"]["delegated_adaptation"]["write_paths"]
            and git(root, "show", "-s", "--format=%P", parent).decode().split() == [rec["candidate_commit"]]
            and changes(root, rec["candidate_commit"], parent) == {output}
            and not git(root, "--literal-pathspecs", "ls-tree", "-z", rec["candidate_commit"], "--", output),
            "Incorrect output materialization in generate mode",
        )
    else:
        verify_candidate(root, rec["candidate_commit"], parent, profile["writes"], profile["write_closure"])
    status = string(record["status"], "status")
    positive = status == "PASS" or (
        status == profile["acceptance"]
        and not re.match(
            r"^(?:FAIL(?:ED)?|STOPP?|BLOCKED|DEFERRED|UNKNOWN|NOT_REQUIRED|N/A)(?:$|\W|_)", status, re.I
        )
    )
    if positive:
        actual = blob(root, parent, profile["output"])
        ref = profile["expected"]
        need(digest(actual) == record.get("subject_sha256"), "Work product digest mismatch")
        if "fields" in ref:
            measured = json.loads(actual, object_pairs_hook=unique_object)
            expected = json.loads(blob(root, st["base"], ref["path"]), object_pairs_hook=unique_object)
            need(
                all(
                    encoded(observation(measured, key)) == encoded(observation(expected, key))
                    for key in ref["fields"]
                ),
                "Evidence does not support the bound product acceptance condition",
            )
        else:
            need(digest(actual) == ref["sha256"], "Result does not establish acceptance of the work item")
        status = "PASS"
    elif status in {"STOP", "FAIL", "DEFERRED", "BLOCKED"}:
        string(record.get("observation"), "observation")
    return {
        "status": status,
        "reported_status": record["status"],
        "seal": seal,
        "result": js,
        "result_sha256": digest(content[js]),
        "subject_sha256": record.get("subject_sha256"),
        "observation": record.get("observation"),
    }


def state_of(root, st):
    ref = "refs/aveli/attempts/" + st["base_sha"]
    tip, records = ledger(root, ref, st)
    profiles = st["profiles"]
    modes = {t["id"]: read_card(Sources(root, st["head"]), t)["mode"] for t in st["plan"]["tasks"]}
    expected_paths = set()
    budget = {
        pool: {
            "limit": dict(v),
            "reserved": dict.fromkeys(v, 0),
            "consumed": dict.fromkeys(v, 0),
            "remaining": dict(v),
        }
        for pool, v in st["policy"]["allocations"].items()
    }
    by_task = {}
    previous_result = None
    completed = []
    for rec in records:
        task = rec["task"]
        if previous_result:
            need(previous_result["status"] != "RESERVED", "Concurrent or unfinished attempts")
            git(root, "merge-base", "--is-ancestor", previous_result["seal"], rec["candidate_commit"])
        snap = st["snapshots"][rec["order_sha256"]]
        seen = dict(st, **snap, historical=True)
        seen["head"] = rec["candidate_commit"]
        ids = [
            sha
            for sha, seal in st["versions"].items()
            if sha != st["base_sha"] and is_ancestor(root, seal, seen["head"])
        ]
        need(rec["order_sha256"] == (ids[-1] if ids else st["base_sha"]), "Attempt on a superseded order revision")
        ready, _ = find_next(root, seen, snap, completed, by_task, budget)
        need(task == ready, "Historical start outside the scope eligible at that time")
        consumed = admission_inputs(root, seen, task, rec["uses"], rec["after"], by_task)
        need(
            rec["signature"] == signature(root, seen, rec["task"], consumed),
            "Incorrect measurement evidence for a historical attempt",
        )
        result = outcome(root, st, rec, modes[task])
        previous_result = result
        rec.update(result)
        expected_paths.add(result_path(rec))
        by_task.setdefault(task, []).append(rec)
        completed.append(rec)
        pool = budget[rec["profile"]["budget_pool"]]
        for k, cost in rec["profile"]["resources"].items():
            pool["remaining"][k] -= cost
            pool["reserved" if rec["status"] == "RESERVED" else "consumed"][k] += cost
            need(pool["remaining"][k] >= 0, "Resource use exceeds original approval")
    # An unrecorded attempt cannot be substituted, or reset by deleting a ref.
    for task in profiles:
        prefix = f"{TASKS}{task}/attempts/"
        found = (
            git(
                root,
                "--literal-pathspecs",
                "log",
                "--no-renames",
                "--diff-filter=A",
                "--format=",
                "--name-only",
                "-z",
                st["base"] + ".." + st["head"],
                "--",
                prefix,
            )
            .decode()
            .split("\0")
        )
        for name in found:
            path = Path(name.strip("\n"))
            if path.name in {"resultat.json", "RESULTAT.md", "observation.json"}:
                need(path.parent.as_posix() in expected_paths, "Sealed attempt lacks an original reservation")
    for candidate, delta in st["deltas"]:
        targets = {entry["consumer"] for entry in delta["add"] + delta.get("refresh", [])} | set(delta["methods"])
        for task in targets:
            observed = [
                r for r in by_task.get(task, []) if r.get("seal") and is_ancestor(root, r["seal"], candidate)
            ]
            if observed:
                prior = observed[-1]
                finding = delta["finding"]
                need(
                    prior["status"] in {"STOP", "FAIL"}
                    and prior["profile"]["stop_scope"] == "local"
                    and finding["path"] == prior["result"]
                    and finding["sha256"] == prior["result_sha256"],
                    "Revision changes a completed task or lacks its verified finding",
                )
    return ref, tip, records, by_task, budget


def selected_deps(st, task):
    return [
        r["producer"]
        for r in st["plan"]["prerequisites"]
        if r["consumer"] == task and r["disposition"] == "produced"
    ]


def upstream(st, task):
    pending = list(selected_deps(st, task))
    found = set()
    while pending:
        other = pending.pop()
        if other not in found:
            found.add(other)
            pending.extend(selected_deps(st, other))
    return found


def is_ancestor(root, older, newer):
    return git(root, "merge-base", older, newer).decode().strip() == older


def usable(root, st, rec):
    if rec["status"] != "PASS":
        return False
    source = {"path": rec["profile"]["output"], "sha256": rec["subject_sha256"]}
    try:
        for path in rec["profile"]["reads"]:
            measured = git(root, "--literal-pathspecs", "ls-tree", "-z", rec["seal"], "--", path)
            current = git(root, "--literal-pathspecs", "ls-tree", "-z", st["head"], "--", path)
            if measured != current:
                return False
            if not st.get("historical") and current:
                Sources(root, st["head"]).bytes({"path": path, "sha256": digest(blob(root, st["head"], path))})
        if st.get("historical"):
            return digest(blob(root, st["head"], source["path"])) == source["sha256"]
        Sources(root, st["head"]).bytes(source)
    except ValueError:
        return False
    return True


def find_next(root, st, report, records, by_task, budget):
    blocked, ready = {}, []
    active = any(r["status"] == "RESERVED" for r in records)
    stopped = {task: rs[-1] for task, rs in by_task.items() if rs[-1]["status"] != "PASS"}
    independent = {frozenset(pair) for pair in st["policy"]["independent"]}
    ranked = [t["id"] for t in st["plan"]["tasks"] if t["id"] in st["allowed"]]
    for task in ranked:
        p = st["profiles"].get(task)
        own = by_task.get(task, [])
        reason = None
        entry = next(t for t in st["plan"]["tasks"] if t["id"] == task)
        protected = any(not c.startswith("local:") for c in entry.get("capability_authorities", {}))
        if task not in report["maximum_feasible_tasks"] or not p or protected:
            reason = "Unverified or external check"
        elif active:
            reason = "Unfinished reservation"
        elif own and own[-1]["status"] == "PASS":
            reason = "Already completed"
        elif any(budget[p["budget_pool"]]["remaining"][k] < v for k, v in p["resources"].items()):
            reason = "Resource limit reached"
        elif any(
            not by_task.get(dep) or not usable(root, st, by_task[dep][-1]) for dep in selected_deps(st, task)
        ):
            reason = "Missing exact successful producer attempt"
        else:
            for other, attempt in stopped.items():
                status = attempt["status"]
                if status not in {"STOP", "FAIL"} or attempt["profile"]["stop_scope"] == "order":
                    reason = "Order-wide or ambiguous stop"
                    break
                if other == task or task in upstream(st, other):
                    continue
                if (
                    other in upstream(st, task)
                    or frozenset((p["budget_pool"], attempt["profile"]["budget_pool"])) not in independent
                ):
                    reason = "Shared dependencies or unproven independence"
                    break
            if not reason and own:
                deps = [by_task[d][-1] for d in selected_deps(st, task)]
                if signature(root, st, task, deps) in [r["signature"] for r in own]:
                    reason = "No measurable new progress"
        if reason:
            blocked[task] = reason
        else:
            ready.append(task)
    return (ready[0] if ready else None), blocked


def signature(root, st, task, consumed):
    evidence = sorted((r["task"], r["subject_sha256"]) for r in consumed)
    measurements = []
    for row in st["plan"]["prerequisites"]:
        if row["consumer"] == task and row["disposition"] == "available" and not row.get("diagnostic"):
            raw = blob(root, st["head"], row["subject"]["path"])
            try:
                raw = encoded(json.loads(raw, object_pairs_hook=unique_object))
            except (UnicodeDecodeError, json.JSONDecodeError):
                pass
            measurements.append((row["input"], digest(raw)))
    return digest(encoded([st["profiles"][task]["method"], evidence, sorted(measurements)]))


def unchanged_paths(root, candidate, paths):
    if paths:
        staged = git(
            root,
            "--literal-pathspecs",
            "diff",
            "--cached",
            "--no-ext-diff",
            "--no-textconv",
            "--name-only",
            "-z",
            candidate,
            "--",
            *sorted(paths),
        )
        need(not staged, "Index differs from the admitted base")
    for path in paths:
        p = root / path
        need(p.resolve() == p, "Symbolic link inside the attempt workspace")
        entry = git(root, "--literal-pathspecs", "ls-tree", "-z", candidate, "--", path)
        if entry:
            ref = {"path": path, "sha256": digest(blob(root, candidate, path))}
            Sources(root, candidate).bytes(ref)
        else:
            need(not p.exists(), "Unreported working files inside the attempt scope")


def admission_inputs(root, st, task, uses, after, by_task):
    past = by_task.get(task, [])
    profile = st["profiles"][task]
    need(set(uses) == set(selected_deps(st, task)), "Select exactly the successful attempts consumed by this task")
    consumed = []
    for key, attempt in uses.items():
        rec = next((r for r in by_task.get(key, []) if r["attempt"] == attempt), None)
        need(
            rec and usable(root, st, rec) and rec["status"] == "PASS" and by_task[key][-1] == rec,
            "Selected attempt fails the current consumer acceptance condition",
        )
        consumed.append(rec)
    if past:
        prior = past[-1]
        need(
            "retry" in st["original"]["delegated_adaptation"]["operations"]
            and profile["root"] in st["original"]["delegated_adaptation"]["consumers"],
            "Retest outside delegation",
        )
        need(
            prior["status"] in {"STOP", "FAIL"} and after == prior["attempt"],
            "Retest lacks the correct sealed predecessor and observation",
        )
        sig = signature(root, st, task, consumed)
        need(all(r["signature"] != sig for r in past), "Method and evidence already tried")
        if profile["method"] != prior["method"]:
            finding = st["findings"].get(task, {})
            need(
                finding.get("path") == prior["result"] and finding.get("sha256") == prior["result_sha256"],
                "Method change lacks the verified finding for the current stop",
            )
        else:
            changed_method_input = any(
                row["consumer"] == task
                and row["disposition"] == "available"
                and not row.get("diagnostic")
                and row["input"]
                in st["original"]["delegated_adaptation"].get("replaceable_inputs", {}).get(task, [])
                and blob(root, prior["seal"], row["evidence"]["path"])
                != blob(root, st["head"], row["evidence"]["path"])
                and blob(root, prior["seal"], row["subject"]["path"])
                != blob(root, st["head"], row["subject"]["path"])
                for row in st["plan"]["prerequisites"]
            )
            need(
                changed_method_input
                or any(
                    r["seal"] != prior["seal"] and is_ancestor(root, prior["seal"], r["seal"])
                    for r in consumed
                    if r["attempt"] not in prior["uses"].values()
                ),
                "Retest lacks a successful changed repair dependency after the stop",
            )
    else:
        need(after is None, "Unexpected previous attempt")
        if task in st["causes"]:
            consumer, finding = st["causes"][task]
            previous = by_task.get(consumer, [])
            if previous:
                stopped = previous[-1]
                need(
                    stopped["status"] in {"STOP", "FAIL"}
                    and finding["path"] == stopped["result"]
                    and finding["sha256"] == stopped["result_sha256"],
                    "Preparation lacks the finding for the relevant stop",
                )
    return consumed


def reserve(root, st, report, options, ref, tip, by_task):
    task = options["reserve"]
    need(
        task == report["next_task"],
        f"Attempt cannot start: {report['blocked'].get(task,'incorrect position in the order')}",
    )
    policy = st["policy"]
    directory = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip()
    need(
        Path(directory).resolve() == Path(policy["git_common_dir"]),
        "Execution location lacks the common Git branch for this order",
    )
    branch = policy["authority_ref"]
    git(root, "check-ref-format", branch)
    need(head_of(root, branch) == st["head"], "Stale or inconsistent authoritative execution branch")
    need(options.get("expect_reservation") == tip, "Stale expected start reservation")
    past = by_task.get(task, [])
    profile = st["profiles"][task]
    subjects = set(profile["reads"] + profile["writes"])
    if any(profile["write_closure"].values()):
        subjects.add(MANIFEST)
    unchanged_paths(root, st["head"], subjects)
    uses = {}
    for arg in options.get("use", []):
        key, sep, value = arg.partition("=")
        need(sep and key not in uses, "Invalid or duplicate successful input")
        uses[key] = value
    after = options.get("after")
    need(
        options.get("observation") == (past[-1]["result"] if past else None),
        "Retest lacks the exact sealed observation data",
    )
    consumed = admission_inputs(root, st, task, uses, after, by_task)
    nth = len(past) + 1
    card = next(t["card"] for t in st["plan"]["tasks"] if t["id"] == task)
    need(
        blob(root, st["head"], card["path"]) == Sources(root, st["head"]).bytes(card, card=True),
        "Unbound execution card",
    )
    data = {
        "version": 2,
        "original": st["base_sha"],
        "original_approved_tasks": st["selected"],
        "order_sha256": st["sha"],
        "previous": tip,
        "task": task,
        "attempt": f"{task}#{nth}",
        "candidate_commit": st["head"],
        "candidate_tree": tree(root, st["head"]),
        "card_sha256": card["sha256"],
        "method": profile["method"],
        "uses": uses,
        "after": after,
        "signature": signature(root, st, task, consumed),
    }
    empty = git(root, "mktree").decode().strip()
    parents = ["-p", tip] if tip != ZERO else []
    new = (
        git(
            root, "commit-tree", empty, *parents, "-p", st["head"], "-F", "-", data=encoded(data), transaction=True
        )
        .decode()
        .strip()
    )
    txn = f"start\nverify {branch} {st['head']}\nupdate {ref} {new} {tip}\nprepare\ncommit\n"
    git(root, "update-ref", "--stdin", data=txn.encode(), transaction=True)
    report.update(data, reservation=new, reservation_head=new)
    pool = report["budget"][profile["budget_pool"]]
    for k, cost in profile["resources"].items():
        pool["reserved"][k] += cost
        pool["remaining"][k] -= cost
    report["next_task"] = None


def validate_attempts(root, order, raw, plan, approved, selected, origin_file, options):
    need(
        "adaptation" not in plan and ((approved is None) == (selected is None)),
        "Incomplete or mixed order binding",
    )
    need(not options or approved is not None, "Attempt admission requires the exact original approval and its task list")
    need(
        not options
        or (options.get("reserve") and not ({"reservation", "project_manifest"} & set(options)))
        or set(options) == {"reservation", "project_manifest"}
        or set(options) == {"attempt_status"},
        "Incomplete attempt",
    )
    st, report = load_order(root, order, raw, plan, approved, selected, origin_file)
    if not approved and "attempt_delta" not in plan:
        return report
    ref, tip, records, by_task, budget = state_of(root, st)
    next_task, blocked = find_next(root, st, report, records, by_task, budget)
    report.update(
        reservation_head=tip,
        attempts=[{k: v for k, v in r.items() if k != "profile"} for r in records],
        budget=budget,
        next_task=next_task,
        blocked=blocked,
    )
    if records and records[-1]["status"] == "RESERVED":
        need(records[-1]["order_sha256"] == st["sha"], "Resolve the active attempt against its own order first")
    if options.get("project_manifest"):
        from tools.verification.plan_write_closure import project_candidate

        need(
            records
            and records[-1]["status"] == "RESERVED"
            and records[-1]["reservation"] == options["reservation"],
            "Manifest projection lacks a current open attempt",
        )
        rec = records[-1]
        profile = rec["profile"]
        unchanged_paths(root, rec["candidate_commit"], {MANIFEST})
        report["projected_manifest"] = project_candidate(
            root,
            rec["candidate_commit"],
            commit_id(options["project_manifest"]),
            profile["writes"],
            profile["write_closure"],
        )
    if options.get("reserve"):
        reserve(root, st, report, options, ref, tip, by_task)
    return report
