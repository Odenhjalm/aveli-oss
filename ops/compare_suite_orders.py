#!/usr/bin/env python3
"""Compare failing pytest node IDs across different test execution orders.

    python3 ops/compare_suite_orders.py natural.txt reverse.txt
"""
from __future__ import annotations

import re
import sys

FAILED_RE = re.compile(r"^(?:FAILED|ERROR)\s+(\S+)")


def failed_ids(path: str) -> set[str]:
    ids: set[str] = set()
    for line in open(path, encoding="utf-8", errors="replace"):
        m = FAILED_RE.match(line.strip())
        if m:
            ids.add(m.group(1).split(" - ")[0])
    return ids


def main() -> int:
    runs = {path: failed_ids(path) for path in sys.argv[1:]}
    if not runs:
        print(__doc__)
        return 2
    everything = set().union(*runs.values())
    in_all = set.intersection(*runs.values()) if runs else set()
    order_dependent = everything - in_all

    for path, ids in runs.items():
        print(f"{path}: {len(ids)} failures")
        for node_id in sorted(ids):
            print(f"   {node_id}")
    print()
    print(f"Failed in every order: {len(in_all)}")
    for node_id in sorted(in_all):
        print(f"   {node_id}")
    print()
    print(f"Failed in some orders: {len(order_dependent)}")
    for node_id in sorted(order_dependent):
        runs_failing = [p for p, ids in runs.items() if node_id in ids]
        print(f"   {node_id}  [{', '.join(runs_failing)}]")
    return 0


if __name__ == "__main__":
    main()
