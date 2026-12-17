"""CI-RUTIN-2026-10-06: evidence from pytest collection and actual reports."""

from __future__ import annotations

from collections import Counter
import hashlib
import json
import os
from pathlib import Path

import pytest

from ops.backend_ci_partition import ROOT, profile_nodes, release_files


def node_id(value: str) -> str:
    return "backend/" + value if value.startswith("tests/") else value


class Evidence:
    def __init__(self, path: Path):
        self.path = path
        self.collection: list[str] = []
        self.profile = os.environ.get("CI_RUTIN_PROFILE", "all")
        self.profile_collection: list[str] = []
        self.selected: list[str] = []
        self.reports: dict[str, list[dict]] = {}
        self.subtests: Counter = Counter()

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_collection_modifyitems(self, items):
        self.collection = [node_id(item.nodeid) for item in items]
        files = release_files(ROOT) if self.profile != "all" else set()
        self.profile_collection = profile_nodes(self.collection, self.profile, files)
        wanted = set(self.profile_collection)
        retained = [item for item in items if node_id(item.nodeid) in wanted]
        removed = [item for item in items if node_id(item.nodeid) not in wanted]
        if removed:
            removed[0].config.hook.pytest_deselected(items=removed)
        items[:] = retained
        yield
        self.selected = [node_id(item.nodeid) for item in items]

    def pytest_runtest_logreport(self, report):
        outcome = (
            "xfail" if report.skipped and hasattr(report, "wasxfail")
            else "xpass" if report.passed and hasattr(report, "wasxfail")
            else report.outcome
        )
        if hasattr(report, "context"):
            self.subtests[outcome] += 1
            return
        self.reports.setdefault(node_id(report.nodeid), []).append({
            "when": report.when, "outcome": outcome,
        })

    def pytest_sessionfinish(self, session, exitstatus):
        outcomes = {}
        for node, reports in self.reports.items():
            bad = [r for r in reports if r["outcome"] != "passed"]
            if bad:
                outcomes[node] = next(
                    (r["outcome"] for r in bad if r["outcome"] == "failed"),
                    bad[0]["outcome"],
                )
            elif any(r["when"] == "call" for r in reports):
                outcomes[node] = "passed"
            else:
                outcomes[node] = "incomplete"
        payload = {
            "head_sha": os.environ.get("CI_RUTIN_SHA"),
            "profile": self.profile,
            "profile_collection": self.profile_collection,
            "group": int(os.environ.get("CI_RUTIN_GROUP", "0")),
            "collection": self.collection,
            "selected": self.selected,
            "collection_sha256": hashlib.sha256(
                json.dumps(sorted(self.collection), separators=(",", ":")).encode()
            ).hexdigest(),
            "outcomes": outcomes,
            "counts": dict(Counter(outcomes.values())),
            "subtests": dict(self.subtests),
            "pytest_exit_status": int(exitstatus),
        }
        self.path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):

    files = release_files(ROOT)
    for item in items:
        if node_id(item.nodeid).split("::", 1)[0] in files:
            item.add_marker(pytest.mark.release_tooling)


def pytest_configure(config):
    config.addinivalue_line("markers", "release_tooling: explicit release controller/replay test files")
    target = os.environ.get("CI_RUTIN_PYTEST_RECEIPT")
    if target:
        config.pluginmanager.register(Evidence(Path(target)), "ci-rutin-evidence")
