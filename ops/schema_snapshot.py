#!/usr/bin/env python3
"""Read a sorted inventory of functions, relations, types and triggers.

    python3 ops/schema_snapshot.py DSN [output.json]
    python3 ops/schema_snapshot.py --diff before.json after.json
"""
from __future__ import annotations

import json
import subprocess
import sys

CATEGORIES = {
    "functions": """
        select n.nspname || '.' || p.proname || '(' ||
               pg_get_function_identity_arguments(p.oid) || ')'
          from pg_proc p
          join pg_namespace n on n.oid = p.pronamespace
         where n.nspname in ('app', 'public', 'auth')
    """,
    "relations": """
        select n.nspname || '.' || c.relname || ':' || c.relkind::text
          from pg_class c
          join pg_namespace n on n.oid = c.relnamespace
         where n.nspname in ('app', 'public', 'auth')
           and c.relkind in ('r', 'v', 'm', 'S', 'p')
    """,
    "types": """
        select n.nspname || '.' || t.typname || ':' || t.typtype::text
          from pg_type t
          join pg_namespace n on n.oid = t.typnamespace
         where n.nspname in ('app', 'public', 'auth')
           and t.typtype in ('e', 'd', 'c')
           and not exists (
               select 1 from pg_class c
                where c.reltype = t.oid and c.relkind in ('r', 'v', 'm', 'p')
           )
    """,
    "triggers": """
        select n.nspname || '.' || c.relname || '.' || t.tgname
          from pg_trigger t
          join pg_class c on c.oid = t.tgrelid
          join pg_namespace n on n.oid = c.relnamespace
         where n.nspname in ('app', 'public', 'auth')
           and not t.tgisinternal
    """,
}


def snapshot(dsn: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for name, sql in CATEGORIES.items():
        proc = subprocess.run(
            ["psql", dsn, "-v", "ON_ERROR_STOP=1", "--no-align",
             "--tuples-only", "-c", sql],
            capture_output=True, text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"{name}: query failed (psql status {proc.returncode})")
        result[name] = sorted(
            ln for ln in proc.stdout.splitlines() if ln.strip()
        )
    return result


def diff(before: dict, after: dict) -> dict[str, dict[str, list[str]]]:
    out: dict[str, dict[str, list[str]]] = {}
    for name in CATEGORIES:
        b, a = set(before.get(name, [])), set(after.get(name, []))
        added, removed = sorted(a - b), sorted(b - a)
        if added or removed:
            out[name] = {"added": added, "removed": removed}
    return out


def main() -> int:
    if len(sys.argv) >= 2 and sys.argv[1] == "--diff":
        before = json.load(open(sys.argv[2]))
        after = json.load(open(sys.argv[3]))
        result = diff(before, after)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if not result else 1
    dsn = sys.argv[1]
    snap = snapshot(dsn)
    payload = json.dumps(snap, indent=2, ensure_ascii=False)
    if len(sys.argv) >= 3:
        open(sys.argv[2], "w").write(payload)
        counts = {k: len(v) for k, v in snap.items()}
        print(f"wrote {sys.argv[2]}: {counts}")
    else:
        print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
