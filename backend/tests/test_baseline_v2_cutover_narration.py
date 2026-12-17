from __future__ import annotations

import ast
import inspect
import io
import json
import tokenize
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from backend.bootstrap import baseline_v2, baseline_v2_cutover as cutover

from ._scratch_database import drop_scratch_database

REPO_ROOT = Path(__file__).resolve().parents[2]
LOCK_PATH = REPO_ROOT / "backend" / "supabase" / "baseline_v2_slots.lock.json"
ADMIN = "postgresql://postgres:postgres@127.0.0.1:5432/postgres"
RELATION = "app.baseline_v2_cutover_runs"


def _lock() -> dict:
    return json.loads(LOCK_PATH.read_text())


def _slot_entries() -> list[dict]:
    return cutover._lock_slot_entries(_lock())


@contextmanager
def _replayed_database(upto: int | None = None):
    lock = _lock()
    name = f"aveli_narr_{uuid4().hex[:10]}"
    conninfo = f"postgresql://postgres:postgres@127.0.0.1:5432/{name}"
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        with psycopg.connect(conninfo, autocommit=True) as conn:
            baseline_v2._ensure_local_substrate(conn)
            for entry in lock["slots"]:
                if upto is None or entry["slot"] <= upto:
                    conn.execute(
                        (REPO_ROOT / entry["path"]).read_text(encoding="utf-8")
                    )
        yield conninfo
    finally:
        drop_scratch_database(ADMIN, name)


@pytest.fixture(scope="module")
def terminal_database():
    """The full lock, replayed — the terminal slot's world."""
    with _replayed_database() as conninfo:
        yield conninfo


@pytest.fixture(scope="module")
def below_threshold_database():
    """The world one slot below the narration introduction."""
    with _replayed_database(upto=cutover.NARRATION_INTRODUCTION_SLOT - 1) as c:
        yield c


def _entries_below_threshold() -> list[dict]:
    return [
        entry
        for entry in _slot_entries()
        if entry["slot"] < cutover.NARRATION_INTRODUCTION_SLOT
    ]


def _narration_ids(conninfo: str) -> list:
    with psycopg.connect(conninfo) as conn:
        return [
            row[0]
            for row in conn.execute(
                f"select id from {RELATION} order by recorded_at, id"
            ).fetchall()
        ]


# --- gate row 1 ---
def test_the_threshold_constant_equals_the_lock_recorded_introduction_slot():
    """The constant follows the lock, never the other way around."""
    introducing = [
        entry["slot"]
        for entry in _lock()["slots"]
        if "baseline_v2_cutover_runs"
        in (REPO_ROOT / entry["path"]).read_text(encoding="utf-8")
    ]
    assert introducing, (
        "no lock slot creates app.baseline_v2_cutover_runs — red until step 2"
    )
    assert min(introducing) == cutover.NARRATION_INTRODUCTION_SLOT


# --- gate row 2 ---
def test_narration_absence_below_the_threshold_is_skipped_lawfully(
    below_threshold_database,
):
    """Below the introduction slot the run completes and writes nothing."""
    result = cutover._run_db_cutover_phase(
        below_threshold_database, _entries_below_threshold()
    )
    assert result["plan"]["action"] == "noop"
    with psycopg.connect(below_threshold_database) as conn:
        exists = conn.execute(
            "select to_regclass(%s)", (RELATION,)
        ).fetchone()[0]
    assert exists is None, "nothing may create the relation below the threshold"


# --- gate row 3 ---
def test_narration_absence_at_or_above_the_threshold_is_a_refusal(
    below_threshold_database, monkeypatch
):
    """At or above the threshold, a missing relation fells the run.

    The threshold is lowered to the database's own slot so the at-threshold
    world is reachable before step 2 exists; the relation is genuinely
    absent and the refusal genuinely fires — nothing is stubbed.
    """
    entries = _entries_below_threshold()
    monkeypatch.setattr(
        cutover,
        "NARRATION_INTRODUCTION_SLOT",
        cutover.NARRATION_INTRODUCTION_SLOT - 1,
    )
    with pytest.raises(psycopg.errors.UndefinedTable):
        cutover._run_db_cutover_phase(below_threshold_database, entries)


# --- gate row 4 ---
def test_a_narration_row_is_written_inside_the_apply_transaction():
    """An apply run leaves exactly one row, written before commit."""
    terminal = _lock()["slots"][-1]["slot"]
    with _replayed_database(upto=terminal - 1) as conninfo:
        result = cutover._run_db_cutover_phase(conninfo, _slot_entries())
        assert result["plan"]["action"] == "apply"
        ids = _narration_ids(conninfo)
        assert len(ids) == 1, "exactly one narration row per apply run"


# --- gate row 5 ---
def test_a_rolled_back_transaction_leaves_no_narration_row(terminal_database):
    """The row can never assert a transition that did not happen."""
    entry = _slot_entries()[-1]
    plan = {
        "action": "noop",
        "current_slot": entry,
        "artifact_slot": entry,
        "target_slot": entry,
    }
    state = {"state_hash": entry["post_state_hash"], "counts": entry["post_counts"]}
    with psycopg.connect(terminal_database) as conn:
        cutover._write_cutover_narration(
            conn,
            plan=plan,
            applied_slots=[],
            pre_state=state,
            post_state=state,
            changed_existing_tables={},
            allowed_existing_table_row_count_changes={},
            dropped_existing_tables={},
            new_tables=[],
            new_table_counts={},
        )
        in_txn = conn.execute(f"select count(*) from {RELATION}").fetchone()[0]
        assert in_txn == 1, "the row must be visible inside its transaction"
        conn.rollback()
        after = conn.execute(f"select count(*) from {RELATION}").fetchone()[0]
    assert after == 0, "a rolled-back transaction must leave no narration row"


# --- gate row 6 ---
def test_a_no_op_run_writes_its_own_narration_row(terminal_database):
    """The no-op witness is written AND survives the connection close —
    autocommit is off on the mutation connection, so a missing explicit
    commit would silently roll the row back."""
    before = len(_narration_ids(terminal_database))
    result = cutover._run_db_cutover_phase(terminal_database, _slot_entries())
    assert result["plan"]["action"] == "noop"
    after = len(_narration_ids(terminal_database))
    assert after == before + 1


# --- gate row 7 ---
def test_two_runs_of_the_same_artifact_write_two_distinct_rows(terminal_database):
    """Only the generated key separates a re-run from its predecessor."""
    before = set(_narration_ids(terminal_database))
    cutover._run_db_cutover_phase(terminal_database, _slot_entries())
    cutover._run_db_cutover_phase(terminal_database, _slot_entries())
    new = set(_narration_ids(terminal_database)) - before
    assert len(new) == 2, "two runs must leave two rows with distinct identities"


# --- gate row 8 ---
def test_a_narration_write_failure_fells_the_run(monkeypatch):
    """Fatal, never best-effort: a genuine write failure fells the whole run.

    A separate non-superuser role can read the replayed schema but cannot
    insert narration. Revoking from the connecting administrator is not
    sufficient when that administrator is a superuser, as in CI. Only ACLs
    change, so schema admission still reaches the real narration write.
    """
    role_name = f"aveli_narr_reader_{uuid4().hex[:10]}"
    real_connect = cutover._connect_with_prestate_fingerprint_timeouts

    @contextmanager
    def connect_as_reader(url):
        with real_connect(url) as conn:
            conn.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(role_name)))
            privileges = conn.execute(
                "select current_user = %s, r.rolsuper, "
                "has_table_privilege(current_user, %s, 'SELECT'), "
                "has_table_privilege(current_user, %s, 'INSERT') "
                "from pg_roles r where r.rolname = current_user",
                (role_name, RELATION, RELATION),
            ).fetchone()
            assert privileges == (True, False, True, False)
            yield conn

    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute(
            sql.SQL("CREATE ROLE {} NOLOGIN NOSUPERUSER").format(
                sql.Identifier(role_name)
            )
        )
        try:
            admin.execute(
                sql.SQL("GRANT {} TO CURRENT_USER").format(sql.Identifier(role_name))
            )
            with _replayed_database() as conninfo:
                with psycopg.connect(conninfo, autocommit=True) as conn:
                    conn.execute(
                        sql.SQL("GRANT USAGE ON SCHEMA app, auth TO {}").format(
                            sql.Identifier(role_name)
                        )
                    )
                    conn.execute(
                        sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA app TO {}").format(
                            sql.Identifier(role_name)
                        )
                    )
                monkeypatch.setattr(
                    cutover, "_connect_with_prestate_fingerprint_timeouts", connect_as_reader
                )
                with pytest.raises(
                    psycopg.errors.InsufficientPrivilege,
                    match="baseline_v2_cutover_runs",
                ):
                    cutover._run_db_cutover_phase(conninfo, _slot_entries())
                assert _narration_ids(conninfo) == [], (
                    "a felled run must leave no narration row behind"
                )
        finally:
            admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role_name)))
            assert admin.execute(
                "select count(*) from pg_roles where rolname = %s", (role_name,)
            ).fetchone()[0] == 0


# --- gate row 9 ---
def test_narration_growth_is_admitted_by_the_guard_widening_not_by_evasion(
    monkeypatch,
):
    slot_entry = {"filename": "V2_9999_not_in_any_allowlist.sql"}
    growth = {RELATION: {"before": 3, "after": 4}}

    allowed, unexpected = cutover._partition_allowed_existing_table_row_count_changes(
        slot_entry, dict(growth)
    )
    assert allowed == growth and unexpected == {}

    shrink = {RELATION: {"before": 4, "after": 3}}
    allowed, unexpected = cutover._partition_allowed_existing_table_row_count_changes(
        slot_entry, dict(shrink)
    )
    assert allowed == {} and unexpected == shrink, "shrink is never admitted"

    monkeypatch.setattr(cutover, "RELATIONS_GROWING_ON_EVERY_RELEASE", frozenset())
    allowed, unexpected = cutover._partition_allowed_existing_table_row_count_changes(
        slot_entry, dict(growth)
    )
    assert allowed == {} and unexpected == growth, (
        "without the widening the same growth must be refused"
    )


# --- gate row 10 ---
def test_the_narration_row_carries_the_db_phase_value_set(terminal_database):
    """Every §5 value, verbatim against the run that wrote the row."""
    before = set(_narration_ids(terminal_database))
    result = cutover._run_db_cutover_phase(terminal_database, _slot_entries())
    plan = result["plan"]
    with psycopg.connect(terminal_database) as conn:
        rows = conn.execute(
            f"select id, recorded_at, promotion_action, current_slot,"
            f" artifact_slot, target_slot, target_last_slot, applied_slots,"
            f" pre_state_hash, pre_counts, post_state_hash, post_counts,"
            f" existing_table_row_counts_unchanged, changed_existing_tables,"
            f" allowed_existing_table_row_count_changes,"
            f" dropped_existing_tables, new_tables, new_table_counts"
            f" from {RELATION} order by recorded_at, id"
        ).fetchall()
    row = [r for r in rows if r[0] not in before][-1]
    assert row[0] is not None and row[1] is not None
    assert row[2] == plan["action"]
    assert row[3] == int(plan["current_slot"]["slot"])
    assert row[4] == int(plan["artifact_slot"]["slot"])
    assert row[5] == int(plan["target_slot"]["slot"])
    assert row[6] == str(plan["target_slot"]["filename"])
    assert row[7] == [slot["filename"] for slot in result["applied_slots"]]
    assert row[8] == str(result["pre_state"]["state_hash"])
    assert row[9] == cutover._normalize_counts(dict(result["pre_state"]["counts"]))
    assert row[10] == str(result["post_state"]["state_hash"])
    assert row[11] == cutover._normalize_counts(dict(result["post_state"]["counts"]))
    assert row[12] is True
    assert row[13] == {} and row[14] == {} and row[15] == {}
    assert row[16] == [] and row[17] == {}


# --- gate row 11 ---
def test_the_narration_row_carries_no_runtime_verdict_and_no_final_state():
    """The insert is the row's only writer; its column set is the claim."""
    columns = set(cutover._NARRATION_INSERT_COLUMNS)
    assert columns == {
        "promotion_action",
        "current_slot",
        "artifact_slot",
        "target_slot",
        "target_last_slot",
        "applied_slots",
        "pre_state_hash",
        "pre_counts",
        "post_state_hash",
        "post_counts",
        "existing_table_row_counts_unchanged",
        "changed_existing_tables",
        "allowed_existing_table_row_count_changes",
        "dropped_existing_tables",
        "new_tables",
        "new_table_counts",
    }
    forbidden = {
        "post_runtime_schema_hash",
        "post_runtime_counts",
        "runtime_profile",
        "runtime_state",
        "final_state",
    }
    assert not (columns & forbidden)
    source = (REPO_ROOT / "backend" / "bootstrap" / "baseline_v2_cutover.py").read_text(
        encoding="utf-8"
    )
    inserts = [
        segment for segment in source.split("insert into ") if segment.startswith("app.")
    ]
    assert len(inserts) == 1, "exactly one insert statement writes the relation"


# --- gate row 12 ---
def _python_code_text(path: Path) -> str:
    """The file's CODE: comments and docstrings stripped, code strings kept.

    A whole-file scan trips on documentation that merely names the relation;
    the requirement is about consumers, and consumers are code. On any parse
    or tokenize failure the full text is returned — over-matching is the
    fail-closed direction for a no-consumer scan.
    """
    source = path.read_text(encoding="utf-8", errors="ignore")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source
    docstring_positions = set()
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            body = getattr(node, "body", [])
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                docstring_positions.add(
                    (body[0].value.lineno, body[0].value.col_offset)
                )
    try:
        kept = []
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT:
                continue
            if token.type == tokenize.STRING and token.start in docstring_positions:
                continue
            kept.append(token.string)
        return "\n".join(kept)
    except tokenize.TokenizeError:
        return source


def _narration_reference_modules(root):
    hits = []
    for package in ("backend", "ops"):
        for path in (root / package).rglob("*.py"):
            # hidden directories (.venv and kin) hold third-party code, not
            # the repository's modules; "tests" holds the build's own tests
            parts = path.relative_to(root).parts
            if "tests" in parts or any(part.startswith(".") for part in parts):
                continue
            if "baseline_v2_cutover_runs" in _python_code_text(path):
                hits.append(path.resolve())
    return sorted(hits)


def test_no_module_outside_the_tests_reads_the_narration_relation():
    writer = Path(inspect.getfile(cutover._write_cutover_narration)).resolve()
    hits = _narration_reference_modules(REPO_ROOT)
    assert hits == [writer], (
        "unexpected readers of the narration relation: "
        f"{[str(p.relative_to(REPO_ROOT)) for p in hits]}"
    )


def test_hidden_checkout_still_detects_an_unauthorised_reader(tmp_path):
    root = tmp_path / ".checkouts" / "candidate"
    backend = root / "backend"
    backend.mkdir(parents=True)
    writer = backend / "writer.py"
    reader = root / "ops" / "reader.py"
    reader.parent.mkdir()
    writer.write_text('def write(c): c.execute("insert into app.baseline_v2_cutover_runs values (1)")')
    reader.write_text('def read(c): return c.execute("select id from app.baseline_v2_cutover_runs")')
    documentation = backend / "documentation.py"
    documentation.write_text('"""app.baseline_v2_cutover_runs"""')
    assert _narration_reference_modules(root) == sorted([reader, writer])


@pytest.mark.parametrize("host,address,database", [
    ("elsewhere.example", "127.0.0.1", "slot192_controller"),
    ("127.0.0.1", "192.0.2.1", "slot192_controller"),
    ("127.0.0.1", "127.0.0.1", "postgres"),
    ("127.0.0.1", "127.0.0.1", "aveli_epv3_customer"),
])
def test_candidate_journal_proof_requires_a_disposable_local_database(host, address, database):
    from types import SimpleNamespace
    from backend.tests import _slot_cutover_journal_proof as proof

    conn = SimpleNamespace(info=SimpleNamespace(host=host, hostaddr=address, dbname=database))
    with pytest.raises(ValueError, match="disposable loopback"):
        proof.assert_candidate_rollback_left_no_journal_entry(conn)
