"""Read the prospective plan-feasibility block in a materialized TASK_ORDER.

From the repository root, run python -B -m tools.verification.plan_feasibility
ORDER.md. At STATE 0 additionally supply --approved-sha256 <approved order
digest> and --task ID for every approved task, in order. These arguments come
from the actual approval. The check neither issues approval nor starts a task.

The single fenced plan-feasibility JSON object has candidate (base commit),
architecture (rationale), requirements (ID to bound source), tasks (ordered
objects with id, card, requirements and, for declared capabilities,
capability_authorities and capability_inputs), prerequisites and through (last task claimed feasible,
or null). Cards use the OS fields and FEASIBILITY_INPUTS: [id, ...]. Each
source reference binds ordinary repository bytes by path and sha256. Authority
and requirement references additionally cite a literal quote in the source.
Citations must be independently assessed for actual authority and completeness.

A prerequisite row names its consumer, input, acceptance (a literal in the
consumer card), when (latest safe verification point), and disposition.
An immutable old card can take inputs and mode from its bound task entry;
fields already present must agree. Each required gate selected by CSVG maps
to an input ID in capability_inputs. A task whose purpose includes performing
the gate can instead map it to {"input": "isolated-target", "measures": "RESULT"}
and name its normal method and result in its card. Admission then tests the
means to perform the measurement; actual success remains its output. For an
available capability, evidence.gates maps the capability to receipt selectors
for capability, executed and result; runtime additionally selects entrypoint,
healthz and readyz. These fields read the real recorded observation, never
the gate plan. The normal method and any required worker or isolation checks
remain subject to the applicable contract and individual admission.

Disposition-specific fields:

* available: authority, environment, subject (byte reference), evidence (byte
  reference plus fields). fields maps input, status, environment, subject_sha256
  to existing JSON keys or JSON Pointers in the recorded observation. A recorded
  commit (candidate) may replace subject_sha256 when its blob matches the
  currently bound subject. If the contract expressly asks for a diagnostic
  outcome, set diagnostic: true and cite its consumer, outcome and diagnostic
  use in the authority. Never use such an observation for successful work.
* produced: producer, authority and write_path, or result_only: true for a
  mode-specific verification result. The producer's card and authority must
  cover its operation. Its future output is not read. A consumer's external
  DEPENDS_ON ID can be bound by an available, external or unresolved row
  whose input has that ID. A quote in a canonical contract, OS or DECISIONS
  can bind the exact producer and write path or capability. To request a new
  grant within an existing delegation, additionally supply requested_from and
  scope on that citation. Its quote must cover the issuer and exact scope.
  Only a write scope ending in '/' covers descendants.
* external: owner, authority, boundary and reentry. Bind the independent
  owner and boundary in its authority citation; name the positive acceptance
  in reentry. Local feasibility stops before this consumer.
* unresolved: reason. Local feasibility stops before this consumer.

A shorter through can deliberately request a bounded preparation order.
A plan may additionally name conditional_through for a later prefix conditional
on documented external gates. STATE 0 checks the exact approved extent. STATE 2
requires the prescribed evidence before each use, even on an already approved
conditional path. Subsequent tasks remain unstarted at any mandatory stop.
An explicitly delegated technical revision uses --adapt-from BASE.md and the
original approval arguments. See tools.verification.plan_adaptation.
See test_plan_feasibility.py for a complete minimal order and source documents. Existing contracts
own the truth of evidence, issuer independence and the individual task gates.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

from tools.verification.capability_router import build_plan, validate_capabilities


class PlanError(ValueError):
    """The proposed order cannot make its submitted feasibility claim."""


def need(condition, message):
    if not condition:
        raise PlanError(message)


def string(value, label):
    need(isinstance(value, str) and value.strip(), f"Empty or invalid value: {label}")
    return value


def unique_object(items):
    result = {}
    for key, value in items:
        need(key not in result, f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def fields(obj, required, optional=()):
    need(isinstance(obj, dict), "Expected a JSON object")
    need(set(required) <= obj.keys() <= set(required) | set(optional),
         f"Invalid fields {sorted(obj)}, required fields {sorted(required)}")


def names(items, label):
    need(isinstance(items, list), f"Expected a list: {label}")
    for item in items:
        string(item, label)
    need(len(items) == len(set(items)), f"Duplicate name: {label}")
    return items


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def safe_path(name):
    string(name, "path")
    path = PurePosixPath(name)
    need(not path.is_absolute() and path.as_posix() == name
         and all(part not in {"", "..", ".git", ".aws", ".ssh", ".codex", ".aveli_akter.jsonl"}
                 and not part.startswith(".env") for part in path.parts)
         and not any(c in name for c in ("\x00", "\n", "\r", "\\", ":")),
         f"Invalid relative path: {name}")
    return name


def git(root, *args, data=b"", transaction=False):
    command = ["git", "--no-replace-objects", "-c", "core.fsmonitor=false", *args]
    env = {key: os.environ[key] for key in ("PATH", "SystemRoot", "WINDIR") if key in os.environ}
    env.update(GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0",
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    if transaction:
        for key in ("HOME", "XDG_CONFIG_HOME"):
            if key in os.environ:
                env[key] = os.environ[key]
        del env["GIT_CONFIG_NOSYSTEM"], env["GIT_CONFIG_GLOBAL"]
    result = subprocess.run(command, cwd=root, capture_output=True, env=env, input=data)
    if transaction and result.returncode:
        raise PlanError("Git rejected the conditional reservation during the reference transaction")
    need(result.returncode == 0, f"Missing or inconsistent Git evidence: {' '.join(args)}")
    return result.stdout


class Sources:
    def __init__(self, root, candidate):
        self.root = root.resolve()
        need(re.fullmatch(r"[a-f0-9]{40}", string(candidate, "candidate")), "Invalid candidate revision")
        need(Path(os.fsdecode(git(root, "rev-parse", "--show-toplevel")).strip()).resolve()
             == self.root, "Run from the repository root")
        git(self.root, "merge-base", "--is-ancestor", candidate, "HEAD")
        self.candidate = candidate

    def bytes(self, ref, *, card=False):
        name = safe_path(ref["path"])
        path = self.root / name
        if not card:
            # Cite regular committed blobs. Evidence must not come from a
            # symlink, executable worktree filter, or a proposed future output.
            raw = git(self.root, "--literal-pathspecs", "ls-tree", "-z", self.candidate, "--", name)
            entry, _, tail = raw.partition(b"\0")
            header, _, filename = entry.partition(b"\t")
            parts = header.split()
            need(not tail and filename == os.fsencode(name) and len(parts) == 3
                 and parts[0] in {b"100644", b"100755"} and parts[1] == b"blob", f"Missing source in the bound candidate: {name}")
            need(digest(git(self.root, "cat-file", "blob", parts[2].decode("ascii"))) == ref["sha256"],
                 f"Candidate source has changed: {name}")
        prefix = self.root
        for part in PurePosixPath(name).parts:
            prefix /= part
            need(not prefix.is_symlink(), f"Evidence path is a symbolic link: {name}")
        need(path.is_file(), f"Evidence file is missing: {name}")
        content = path.read_bytes()
        need(digest(content) == ref["sha256"], f"Raw file digest mismatch: {name}")
        return content

    def citation(self, ref, *, authority=False, delegation=False):
        fields(ref, ("path", "sha256", "quote"), ("requested_from", "scope") if delegation else ())
        if authority:
            path = safe_path(ref["path"])
            need(path.startswith("actual_truth/contracts/") or path in {
                "actual_truth/Aveli_System_Decisions.md", "actual_truth/aveli_system_manifest.json",
                "aveli_os/AVELI_OPERATING_SYSTEM.md", "aveli_os/AVELI_EXECUTION_POLICY.md",
                "aveli_os/AVELI_EXECUTION_WORKFLOW.md",
            }, f"Source is not a canonical authority: {path}")
        text = self.bytes(ref).decode()
        quote = string(ref["quote"], "quote")
        need(quote in text, f"Missing citation: {ref['path']}")
        return quote


def mentions(text, value):
    """Match a cited ID/path, not a prefix of a different ID/path."""
    return re.search(r"(?<![\w./:-])" + re.escape(value) + r"(?![\w/:-]|\.[\w])", text) is not None


def permission(sources, ref, actor, target):
    quote = sources.citation(ref, authority=True, delegation=True)
    if "requested_from" not in ref and "scope" not in ref:
        need(mentions(quote, actor) and mentions(quote, target),
             f"Authority does not cover {actor} {target}")
        return quote
    issuer, scope = string(ref["requested_from"], "requested_from"), string(ref["scope"], "scope")
    need(mentions(quote, issuer) and mentions(quote, scope), "Unbound delegation source")
    if target != scope:
        need(scope.endswith("/") and target.startswith(scope)
             and safe_path(scope[:-1]), f"Outside the delegated write set: {target}")
    return quote


def card_list(text, field):
    # The canonical card styles use either one bracketed declaration or a
    # list of '-' items. A duplicate declaration cannot change the approved one.
    matches = list(re.finditer(rf"^{field}:[ \t]*(.*)$", text, re.M))
    need(len(matches) == 1, f"The card must specify exactly one {field}")
    value = matches[0][1].strip()
    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1].strip()
        items = [item.strip().strip("'\042") for item in inner.split(",")] if inner else []
    else:
        need(not value, f"Invalid card list: {field}")
        lines = re.match(r"(?:\n[ \t]*-[ \t]+[^\n]+)+", text[matches[0].end():])
        need(lines is not None, f"Use [] for an empty list: {field}")
        items = re.findall(r"^[ \t]*-[ \t]+(.+)$", lines[0], re.M)
    return names(items, field)


def read_card(sources, task):
    fields(task, ("id", "card", "requirements"), ("capability_authorities", "capability_inputs", "inputs", "mode"))
    task_id = string(task["id"], "task ID")
    need(re.fullmatch(r"[\w.-]+", task_id) and not task_id.startswith("."), "Invalid task ID")
    ref = task["card"]
    fields(ref, ("path", "sha256"))
    need(ref["path"].startswith("actual_truth/DETERMINED_TASKS/")
         and Path(ref["path"]).name == f"{task_id}.md", f"Incorrect task card: {task_id}")
    text = sources.bytes(ref, card=True).decode()
    kinds = re.findall(r"^TYPE:[ \t]*(\S+)[ \t]*$", text, re.M)
    need(len(kinds) == 1 and kinds[0] in {"OWNER", "GATE", "AGGREGATE"}, f"Incorrect task type: {task_id}")
    inputs = re.findall(r"^input\(task=([^,]+),\s*mode=([a-z]+)\)[ \t]*$", text, re.M)
    modes = re.findall(r"^MODE:[ \t]*(\S+)[ \t]*$", text, re.M)
    need(len(inputs) <= 1 and len(modes) <= 1 and (not inputs or inputs[0][0] == task_id),
         f"Task identity or mode mismatch: {task_id}")
    bound = set(modes)
    if inputs:
        bound.add(inputs[0][1])
    if "mode" in task:
        bound.add(task["mode"])
    need(len(bound) == 1 and bound <= {"generate", "execute", "confirm"}, f"Missing or conflicting modes: {task_id}")
    mode = bound.pop()
    caps = validate_capabilities(card_list(text, "REQUIRES_CAPABILITIES"))
    grants = task.get("capability_authorities", {})
    need(isinstance(grants, dict) and set(grants) == set(caps), f"Unbound capabilities: {task_id}")
    for cap in caps:
        need(not cap.startswith("mcp:"), "Internal MCP access is paused")
        if grants[cap] is not None:
            permission(sources, grants[cap], task_id, cap)
        if cap.startswith("external:provider:"):
            # This distribution ships no external provider registry.
            raise PlanError(f"Unregistered provider: {cap}")
    profile = ("deployment" if "deployment:execute" in caps else
               "release" if "release:verification" in caps else "capability")
    expanded = build_plan(profile=profile, required_capabilities=caps).required_capabilities
    gate_inputs = task.get("capability_inputs", {})
    need(isinstance(gate_inputs, dict) and set(gate_inputs) == set(expanded),
         f"Missing mapping from capability check to prerequisite: {task_id}")
    if re.search(r"^FEASIBILITY_INPUTS:", text, re.M):
        declared = card_list(text, "FEASIBILITY_INPUTS")
        need("inputs" not in task or names(task["inputs"], "inputs") == declared,
             f"Execution inputs differ from the card: {task_id}")
    else:
        need("inputs" in task, f"The card or its bound inputs must specify every prerequisite: {task_id}")
        declared = names(task["inputs"], "inputs")
    return {"text": text, "type": kinds[0], "mode": mode, "inputs": declared,
            "deps": card_list(text, "DEPENDS_ON"), "gates": gate_inputs, "grants": grants}


def observation(data, selector):
    selector = string(selector, "primary evidence field")
    parts = selector[1:].split("/") if selector.startswith("/") else [selector]
    for part in parts:
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(data, list):
            need(key.isdecimal() and int(key) < len(data), f"Evidence lacks measurement field {selector}")
            data = data[int(key)]
        else:
            need(isinstance(data, dict) and key in data, f"Evidence lacks measurement field {selector}")
            data = data[key]
    return data


COMMON = ("consumer", "input", "when", "acceptance", "disposition")


def check_row(row, sources, cards):
    kind = row["disposition"]
    consumer, item = row["consumer"], row["input"]
    acceptance = string(row["acceptance"], "acceptance")
    string(row["when"], "when")
    need(acceptance in cards[consumer]["text"], f"Unbound consumer acceptance: {consumer} {item}")
    if kind == "unresolved":
        fields(row, (*COMMON, "reason"))
        string(row["reason"], "reason")
        return
    if kind == "available":
        fields(row, (*COMMON, "authority", "environment", "subject", "evidence"), ("diagnostic",))
        authority = sources.citation(row["authority"], authority=True)
        fields(row["subject"], ("path", "sha256"))
        subject = sources.bytes(row["subject"])
        evidence = row["evidence"]
        fields(evidence, ("path", "sha256", "fields"), ("gates",))
        path = PurePosixPath(safe_path(evidence["path"]))
        sealed = (str(path).startswith("actual_truth/DETERMINED_TASKS/")
                  and path.name.lower() == "resultat.json" and mentions(authority, path.parent.name))
        need(mentions(authority, item) and (mentions(authority, str(path)) or sealed),
             f"Incorrect evidence authority for {item}")
        record = json.loads(sources.bytes(evidence), object_pairs_hook=unique_object)
        expected = {"input": item, "status": acceptance, "environment": string(row["environment"], "environment"),
                    "subject_sha256": row["subject"]["sha256"]}
        if "candidate" in evidence["fields"]:
            expected.pop("subject_sha256")
            fields(evidence["fields"], (*expected, "candidate"))
            measured = observation(record, evidence["fields"]["candidate"])
            need(isinstance(measured, str) and re.fullmatch(r"[a-f0-9]{40}", measured),
                 f"Invalid measurement candidate: {item}")
            git(sources.root, "merge-base", "--is-ancestor", measured, sources.candidate)
            need(git(sources.root, "cat-file", "blob", f"{measured}:{row['subject']['path']}") == subject,
                 f"Measurement refers to another source: {item}")
        else:
            fields(evidence["fields"], expected)
        for key, value in expected.items():
            need(observation(record, evidence["fields"][key]) == value, f"Incorrect evidence value: {consumer} {item} {key}")
        gates = evidence.get("gates", {})
        need(isinstance(gates, dict), f"Invalid check evidence: {item}")
        for cap, selectors in gates.items():
            expected_gate = {"capability": cap, "executed": True, "result": "PASS"}
            if cap == "local:backend-runtime":
                expected_gate.update(entrypoint="backend.bootstrap.run_server", healthz=200, readyz=200)
            fields(selectors, expected_gate)
            for key, value in expected_gate.items():
                actual = observation(record, selectors[key])
                need(type(actual) is type(value) and actual == value, f"Executed check does not match: {item} {cap} {key}")
        negative = re.match(r"^(?:FAIL(?:ED)?|STOPP?|BLOCKED|DEFERRED|NOT_REQUIRED|N/A|UNKNOWN)(?:$|\W|_)",
                            acceptance, re.I)
        if "diagnostic" in row:
            need(row["diagnostic"] is True and "diagnos" in authority.lower()
                 and mentions(authority, consumer) and mentions(authority, acceptance),
                 f"Unauthorized diagnostic use: {item}")
        else:
            need(not negative, f"Evidence does not establish success: {item}")
    elif kind == "produced":
        fields(row, (*COMMON, "authority", "producer"), ("write_path", "result_only"))
        producer = row["producer"]
        need(producer in cards and producer in cards[consumer]["deps"], f"Missing producer dependency: {producer}")
        owner = cards[producer]
        need(acceptance in owner["text"], f"Unbound producer result: {producer}")
        if "write_path" in row:
            path = safe_path(row["write_path"])
            permission(sources, row["authority"], producer, path)
            need("result_only" not in row and owner["mode"] != "confirm"
                 and owner["type"] == "OWNER" and mentions(owner["text"], path),
                 f"Unauthorized producer output: {producer} {path}")
        else:
            authority = sources.citation(row["authority"], authority=True)
            need(row.get("result_only") is True and mentions(authority, producer) and acceptance in authority,
                 f"Producer lacks an authorized verification result: {producer}")
    elif kind == "external":
        fields(row, (*COMMON, "authority", "owner", "boundary", "reentry"))
        authority = sources.citation(row["authority"], authority=True)
        owner = string(row["owner"], "owner")
        boundary = string(row["boundary"], "boundary")
        need(mentions(authority, owner) and boundary in authority and mentions(authority, item)
             and acceptance in authority
             and acceptance in string(row["reentry"], "reentry"), f"Unbound external boundary: {item}")
    else:
        raise PlanError(f"Unknown disposition: {kind}")


def gate_input(binding):
    return binding.get("input") if isinstance(binding, dict) else binding


def verify_capability_inputs(task_id, cards, rows):
    card = cards[task_id]
    for cap, binding in card["gates"].items():
        item = string(gate_input(binding), "capability check input")
        need(item in card["inputs"], f"Unbound capability prerequisite: {task_id} {cap}")
        row = rows[task_id, item]
        disposition = row["disposition"]
        if cap in card["grants"] and card["grants"][cap] is None:
            need(disposition in {"external", "unresolved"}, f"Missing capability authority: {task_id} {cap}")
        if isinstance(binding, dict):
            fields(binding, ("input", "measures"))
            result = string(binding["measures"], "measures")
            need(card["mode"] in {"execute", "confirm"} and result in card["text"] and
                 not re.search(r"(?:PLAN_ONLY|VERIFICATION_PLAN|NOT_REQUIRED)", result),
                 f"Invalid self-measurement task: {task_id} {cap}")
            if cap == "local:baseline-replay":
                need(result == "SCHEMA_REPLAY_VERIFIED", f"Incorrect baseline replay result: {task_id}")
            if cap == "local:backend-runtime":
                need(result == "LOCAL_RUNTIME_VERIFIED", f"Incorrect backend measurement result: {task_id}")
                need(all(name in card["text"] for name in ("backend.bootstrap.run_server", "/healthz", "/readyz")),
                     f"Measurement task lacks standard backend checks: {task_id}")
            continue
        if disposition == "available":
            need(not row.get("diagnostic") and cap in row["evidence"].get("gates", {}),
                 f"Missing execution evidence for capability: {task_id} {cap}")
        elif disposition == "produced":
            producer = cards[row["producer"]]
            measure = producer["gates"].get(cap)
            need(isinstance(measure, dict) and measure.get("measures") == row["acceptance"],
                 f"Missing authorized measurement owner: {task_id} {cap}")


def order_data(raw):
    blocks = re.findall(r"^`{3}plan-feasibility[ \t]*\n(.*?)^`{3}[ \t]*$", raw.decode(), re.M | re.S)
    need(len(blocks) == 1, "The order must contain exactly one plan-feasibility block")
    plan = json.loads(blocks[0], object_pairs_hook=unique_object)
    if "attempt_delta" in plan:
        fields(plan, ("candidate", "attempt_delta"))
        return plan
    fields(plan, ("candidate", "architecture", "through", "requirements", "tasks", "prerequisites"),
           ("conditional_through", "delegated_adaptation", "adaptation", "attempt_policy"))
    return plan


def validate(root, order, approved_sha256=None, selected=None, adapt_from=None, *, attempts=None):
    raw = order.read_bytes()
    plan = order_data(raw)
    from tools.verification import plan_adaptation
    if "attempt_policy" in plan or "attempt_delta" in plan:
        from tools.verification.plan_attempts import validate_attempts
        return validate_attempts(root, order, raw, plan, approved_sha256, selected, adapt_from, attempts or {})
    need(not attempts, "Attempt admission requires the version approved in advance")
    if "adaptation" in plan or adapt_from is not None:
        need("adaptation" in plan and adapt_from is not None, "A revised order requires its original delegation source")
        return plan_adaptation.revision(root, order, raw, plan, adapt_from, approved_sha256, selected)
    if "delegated_adaptation" in plan:
        plan_adaptation.envelope(plan, order.relative_to(root).as_posix())
    return validate_order(root, raw, plan, approved_sha256, selected)


def validate_order(root, raw, plan, approved_sha256=None, selected=None, *, source_view=None, technical_edges=()):
    sources = source_view or Sources(root, plan["candidate"])
    string(plan["architecture"], "architecture")
    requirements = plan["requirements"]
    need(isinstance(requirements, dict) and requirements, "Missing product requirements")
    for requirement, ref in requirements.items():
        string(requirement, "requirement")
        sources.citation(ref)
    cards, covered = {}, set()
    need(isinstance(plan["tasks"], list) and plan["tasks"], "The order contains no tasks")
    for task in plan["tasks"]:
        card = read_card(sources, task)
        task_id = task["id"]
        need(task_id not in cards, f"Duplicate task: {task_id}")
        for req in names(task["requirements"], "requirements"):
            need(req in requirements and (mentions(card["text"], req) or requirements[req]["quote"] in card["text"]),
                 f"Unbound product requirement consumer: {task_id} {req}")
            covered.add(req)
        cards[task_id] = card
    need(covered == set(requirements), "Incomplete requirement coverage")
    for row in technical_edges:
        card = cards[row["consumer"]]
        need(row["input"] not in card["inputs"], "Duplicate technical prerequisite")
        card["inputs"].append(row["input"])
        if row["producer"] not in card["deps"]:
            card["deps"].append(row["producer"])
    order_ids = list(cards)
    rows = {}
    need(isinstance(plan["prerequisites"], list), "Missing prerequisite list")
    for row in plan["prerequisites"]:
        consumer, item = row["consumer"], row["input"]
        need(consumer in cards and item in cards[consumer]["inputs"], f"Unknown input dependency: {consumer} {item}")
        need((consumer, item) not in rows, f"Duplicate disposition: {consumer} {item}")
        check_row(row, sources, cards)
        rows[consumer, item] = row
    limit = len(cards)
    for position, (task_id, card) in enumerate(cards.items()):
        for item in card["inputs"]:
            need((task_id, item) in rows, f"Missing prerequisite: {task_id} {item}")
            if rows[task_id, item]["disposition"] in {"unresolved", "external"}:
                limit = min(limit, position)
        verify_capability_inputs(task_id, cards, rows)
        for dep in card["deps"]:
            if dep in cards:
                need(dep in order_ids[:position], f"Invalid topological order: {task_id} {dep}")
                need(any(rows[task_id, i].get("producer") == dep for i in card["inputs"]),
                     f"Missing producer evidence: {task_id} {dep}")
            else:
                need((task_id, dep) in rows
                     and rows[task_id, dep]["disposition"] in {"available", "external", "unresolved"},
                     f"Unbound predecessor outside the order: {dep}")
    through = plan["through"]
    need(through is None or through in cards, "Unknown feasibility boundary")
    count = 0 if through is None else order_ids.index(through) + 1
    need(count <= limit, "Claimed feasibility crosses an unresolved or external boundary")
    prefix = order_ids[:count]
    conditional = []
    boundaries = [row for row in rows.values() if row["disposition"] in {"unresolved", "external"}]
    if "conditional_through" in plan:
        last = plan["conditional_through"]
        need(last in cards and order_ids.index(last) >= limit and count == limit,
             "Conditional orders require a named external boundary after the feasible tasks")
        conditional = order_ids[count:order_ids.index(last) + 1]
        need(all(row["disposition"] == "external" for row in boundaries if row["consumer"] in conditional),
             "Unresolved prerequisite in conditional order")
    admitted = approved_sha256 is not None or selected is not None
    if admitted:
        need(approved_sha256 == digest(raw) and selected and selected in (prefix, prefix + conditional),
             "Order identity or scope differs from owner approval")
    return {"order_sha256": digest(raw), "validated_tasks": order_ids,
            "approval_binding": "MATCH" if admitted else "NOT_CHECKED", "approved_tasks": selected if admitted else [],
            "feasibility": "FULL" if count == len(cards) else ("BOUNDED" if prefix else "BLOCKED"),
            "feasible_tasks": prefix, "maximum_feasible_tasks": order_ids[:limit],
            "conditional_tasks": conditional, "boundaries": boundaries,
            "execution_readiness": "NOT_MEASURED", "implementation_result": "NOT_MEASURED"}


def main():
    parser = argparse.ArgumentParser(description="Check the feasibility evidence for a work order.")
    parser.add_argument("order", type=Path)
    parser.add_argument("--adapt-from", type=Path, help="Original order with explicit delegation")
    parser.add_argument("--approved-sha256")
    parser.add_argument("--task", action="append")
    parser.add_argument("--attempt-status", action="store_true", help="Read verified attempts and remaining resources")
    parser.add_argument("--reserve", help="Reserve an authorized attempt before starting work")
    parser.add_argument("--expect-reservation", help="Expected previous reservation on the shared execution branch")
    parser.add_argument("--use", action="append", help="Consumed successful attempt, PRODUCER=ID#N")
    parser.add_argument("--after", help="Previous stopped attempt for this task")
    parser.add_argument("--observation", help="Path to the sealed observation from the previous attempt")
    parser.add_argument("--project-manifest", help="Derive a manifest for the proposed source against an open attempt")
    parser.add_argument("--reservation", help="Exact active reservation for the projection")
    args = parser.parse_args()
    try:
        root = Path.cwd()
        order = args.order.absolute()
        name = order.relative_to(root).as_posix()
        safe_path(name)
        need(order.resolve() == order and order.is_file() and order.suffix == ".md", "Invalid order file")
        options = {k: getattr(args, k) for k in ("attempt_status", "reserve", "expect_reservation", "use", "after", "observation", "project_manifest", "reservation")
                   if getattr(args, k)}
        report = validate(root, order, args.approved_sha256, args.task, args.adapt_from, attempts=options)
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"STOP. {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
