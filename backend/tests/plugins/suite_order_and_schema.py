from __future__ import annotations

import json
import os
import random
import subprocess
from collections import OrderedDict

_ORDER = os.environ.get("IKS016_ORDER", "natural")
_SEED = int(os.environ.get("IKS016_SEED", "0"))
_SNAP = os.environ.get("IKS016_SCHEMA_SNAPSHOTS") == "1"
_REPORT = os.environ.get("IKS016_REPORT", "iks016_schema_report.jsonl")
_DSN = os.environ.get(
    "AVELI_TEST_DATABASE_URL",
    "postgresql://postgres:postgres@127.0.0.1:5432/aveli_test",
)

_CATEGORIES = {
    "functions": (
        "select n.nspname || '.' || p.proname || '(' || "
        "pg_get_function_identity_arguments(p.oid) || ')' "
        "from pg_proc p join pg_namespace n on n.oid = p.pronamespace "
        "where n.nspname in ('app','public','auth')"
    ),
    "relations": (
        "select n.nspname || '.' || c.relname || ':' || c.relkind::text "
        "from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname in ('app','public','auth') "
        "and c.relkind in ('r','v','m','S','p')"
    ),
    "columns": (
        "select table_schema || '.' || table_name || '.' || column_name "
        "from information_schema.columns "
        "where table_schema in ('app','public','auth')"
    ),
    "types": (
        "select n.nspname || '.' || t.typname || ':' || t.typtype::text "
        "from pg_type t join pg_namespace n on n.oid = t.typnamespace "
        "where n.nspname in ('app','public','auth') "
        "and t.typtype in ('e','d','c') "
        "and not exists (select 1 from pg_class c where c.reltype = t.oid "
        "and c.relkind in ('r','v','m','p'))"
    ),
    "triggers": (
        "select n.nspname || '.' || c.relname || '.' || t.tgname "
        "from pg_trigger t join pg_class c on c.oid = t.tgrelid "
        "join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname in ('app','public','auth') and not t.tgisinternal"
    ),
}


def _snapshot() -> dict[str, frozenset[str]]:
    out: dict[str, frozenset[str]] = {}
    for name, sql in _CATEGORIES.items():
        proc = subprocess.run(
            ["psql", _DSN, "-v", "ON_ERROR_STOP=1", "--no-align",
             "--tuples-only", "-c", sql],
            capture_output=True, text=True,
        )
        if proc.returncode != 0:
            out[name] = frozenset({f"SNAPSHOT_ERROR: {proc.stderr.strip()[:120]}"})
        else:
            out[name] = frozenset(
                ln for ln in proc.stdout.splitlines() if ln.strip()
            )
    return out


class Iks016Plugin:
    def __init__(self) -> None:
        self._before: dict[str, frozenset[str]] | None = None
        self._current_module: str | None = None

    # ── Ordning ──
    def pytest_collection_modifyitems(self, session, config, items):
        if _ORDER == "natural":
            return
        groups: "OrderedDict[str, list]" = OrderedDict()
        for item in items:
            groups.setdefault(str(item.fspath), []).append(item)
        keys = list(groups)
        if _ORDER == "reverse":
            keys.reverse()
        elif _ORDER == "random":
            random.Random(_SEED).shuffle(keys)
        else:
            raise ValueError(f'IKS016_ORDER={_ORDER!r} is unsupported')
        items[:] = [item for key in keys for item in groups[key]]

    # ── Schemadiff per fil ──
    def _emit(self, module: str, before, after) -> None:
        diff = {}
        for name in _CATEGORIES:
            added = sorted(after[name] - before[name])
            removed = sorted(before[name] - after[name])
            if added or removed:
                diff[name] = {"added": added, "removed": removed}
        if diff:
            with open(_REPORT, "a") as fh:
                fh.write(json.dumps(
                    {"module": module, "diff": diff}, ensure_ascii=False
                ) + "\n")

    def pytest_runtest_logstart(self, nodeid, location):
        if not _SNAP:
            return
        module = nodeid.split("::", 1)[0]
        if module == self._current_module:
            return
        after = _snapshot()
        if self._current_module is not None and self._before is not None:
            self._emit(self._current_module, self._before, after)
        self._current_module = module
        self._before = after

    def pytest_sessionfinish(self, session, exitstatus):
        if not _SNAP or self._current_module is None or self._before is None:
            return
        self._emit(self._current_module, self._before, _snapshot())


def pytest_configure(config):
    config.pluginmanager.register(Iks016Plugin(), "iks016")
