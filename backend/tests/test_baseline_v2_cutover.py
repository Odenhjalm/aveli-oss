from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from psycopg import sql

from backend.bootstrap import baseline_v2_cutover

ROOT = Path(__file__).resolve().parents[2]
LOCK_PATH = ROOT / "backend" / "supabase" / "baseline_v2_slots.lock.json"


def _load_lock() -> dict:
    return json.loads(LOCK_PATH.read_text(encoding="utf-8"))


def _lock_entries() -> list[dict]:
    return baseline_v2_cutover._lock_slot_entries(_load_lock())


_CHECKPOINT_PREFIX = "BASELINE_V2_CUTOVER_CHECKPOINT="
_STATE_FINGERPRINT_STEP_PREFIX = "BASELINE_V2_CUTOVER_STATE_FINGERPRINT_STEP="


def _checkpoint_names(output: str) -> list[str]:
    return [
        line.removeprefix(_CHECKPOINT_PREFIX)
        for line in output.splitlines()
        if line.startswith(_CHECKPOINT_PREFIX)
    ]


def _state_fingerprint_timing_steps(output: str) -> list[str]:
    return [
        line.removeprefix(_STATE_FINGERPRINT_STEP_PREFIX)
        for line in output.splitlines()
        if line.startswith(_STATE_FINGERPRINT_STEP_PREFIX)
    ]


def _assert_checkpoint_order(names: list[str], expected: list[str]) -> None:
    cursor = 0
    for checkpoint in expected:
        try:
            index = names.index(checkpoint, cursor)
        except ValueError as exc:
            raise AssertionError(
                f"missing checkpoint {checkpoint!r} after {names[:cursor]!r}; "
                f"observed={names!r}"
            ) from exc
        cursor = index + 1


def _successful_main_result() -> dict:
    lock = _load_lock()
    final_entry = _lock_entries()[-1]
    return {
        "action": "noop",
        "current_slot": final_entry["slot"],
        "artifact_slot": final_entry["slot"],
        "target_slot": final_entry["slot"],
        "target_last_slot": final_entry["filename"],
        "applied_slots": [],
        "pre_state": {
            "state_hash": final_entry["post_state_hash"],
            "counts": final_entry["post_counts"],
        },
        "post_state": {
            "state_hash": final_entry["post_state_hash"],
            "counts": final_entry["post_counts"],
        },
        "existing_tables": [],
        "existing_table_row_counts_unchanged": True,
        "changed_existing_tables": {},
        "new_tables": [],
        "new_table_counts": {},
        "runtime_profile": "hosted_supabase",
        "runtime_state": "verified",
        "post_runtime": {
            "schema_hash": lock["schema_verification"]["expected_schema_hash"],
            "counts": lock["schema_verification"]["expected_counts"],
        },
        "session_timeout_proof": {"checked": True},
        "transaction_timeout_proof": None,
        "runtime_timeout_proof": {"checked": True},
    }


def test_cutover_lock_matches_current_lock_final_slot() -> None:
    entries = _lock_entries()
    lock = _load_lock()

    assert entries[-1]["slot"] == len(lock["slots"])
    assert entries[-1]["filename"] == lock["slots"][-1]["filename"]
    assert entries[-1]["path"] == lock["slots"][-1]["path"]
    assert entries[-1]["sha256"] == lock["slots"][-1]["sha256"]
    assert entries[-1]["post_counts"] == lock["schema_verification"]["expected_counts"]


def test_cutover_plan_noops_when_db_already_matches_current_final_slot() -> None:
    entries = _lock_entries()
    final_slot = len(entries)
    plan = baseline_v2_cutover._build_cutover_plan(
        entries,
        {
            "state_hash": entries[-1]["post_state_hash"],
            "counts": entries[-1]["post_counts"],
        },
    )

    assert plan["action"] == "noop"
    assert plan["current_slot"]["slot"] == final_slot
    assert plan["target_slot"]["slot"] == final_slot
    assert plan["artifact_slot"]["slot"] == final_slot
    assert plan["applied_slot"] is None


def test_cutover_plan_applies_exact_next_slot_for_current_release() -> None:
    entries = _lock_entries()
    final_slot = len(entries)
    plan = baseline_v2_cutover._build_cutover_plan(
        entries,
        {
            "state_hash": entries[-2]["post_state_hash"],
            "counts": entries[-2]["post_counts"],
        },
    )

    assert plan["action"] == "apply"
    assert plan["current_slot"]["slot"] == final_slot - 1
    assert plan["target_slot"]["slot"] == final_slot
    assert plan["artifact_slot"]["slot"] == final_slot
    assert plan["applied_slot"]["filename"] == entries[-1]["filename"]


def test_state_fingerprint_uses_optimized_view_lookup_and_section_checkpoints(
    capsys,
    monkeypatch,
) -> None:
    calls: list[tuple[str, tuple]] = []

    def _fake_fetchall(conn, statement: str, params: tuple = ()) -> list[tuple]:
        del conn
        calls.append((statement, params))
        if "as viewname" in statement and "pg_get_viewdef" not in statement:
            return [
                ("app", "Published Teacher Profiles!", 101),
                ("app", "teacher_cards", 102),
            ]
        if "pg_get_viewdef(%s::oid)" in statement:
            return [(f"select {params[0]}",)]
        return []

    monkeypatch.setattr(baseline_v2_cutover.baseline_v2, "_fetchall", _fake_fetchall)

    first_hash = baseline_v2_cutover._state_fingerprint(object())
    second_hash = baseline_v2_cutover._state_fingerprint(object())

    assert first_hash == second_hash
    view_list_statements = [
        statement
        for statement, _params in calls
        if "as viewname" in statement and "pg_get_viewdef" not in statement
    ]
    assert len(view_list_statements) == 2
    view_list_statement = view_list_statements[0]
    assert "from pg_class c" in view_list_statement
    assert "join pg_namespace n on n.oid = c.relnamespace" in view_list_statement
    assert "n.nspname = 'app'" in view_list_statement
    assert "c.relkind = 'v'" in view_list_statement
    assert "c.oid" in view_list_statement
    assert "order by 1, 2" in view_list_statement
    assert "from pg_views" not in view_list_statement
    assert "pg_get_viewdef(c.oid)" not in "\n".join(
        statement for statement, _params in calls
    )
    definition_calls = [
        (statement, params)
        for statement, params in calls
        if "pg_get_viewdef(%s::oid)" in statement
    ]
    assert definition_calls == [
        ("select pg_get_viewdef(%s::oid)", (101,)),
        ("select pg_get_viewdef(%s::oid)", (102,)),
        ("select pg_get_viewdef(%s::oid)", (101,)),
        ("select pg_get_viewdef(%s::oid)", (102,)),
    ]

    output = capsys.readouterr().out
    checkpoints = _checkpoint_names(output)
    _assert_checkpoint_order(
        checkpoints,
        [
            "state_fingerprint.enums.start",
            "state_fingerprint.enums.complete",
            "state_fingerprint.relations.start",
            "state_fingerprint.relations.complete",
            "state_fingerprint.columns.start",
            "state_fingerprint.columns.complete",
            "state_fingerprint.constraints.start",
            "state_fingerprint.constraints.complete",
            "state_fingerprint.triggers.start",
            "state_fingerprint.triggers.complete",
            "state_fingerprint.functions.start",
            "state_fingerprint.functions.complete",
            "state_fingerprint.views.start",
            "state_fingerprint.views.list.start",
            "state_fingerprint.views.list.complete",
            "state_fingerprint.views.view.published_teacher_profiles.start",
            "state_fingerprint.views.view.published_teacher_profiles.complete",
            "state_fingerprint.views.view.teacher_cards.start",
            "state_fingerprint.views.view.teacher_cards.complete",
            "state_fingerprint.views.complete",
            "state_fingerprint.indexes.start",
            "state_fingerprint.indexes.complete",
            "state_fingerprint.relation_comments.start",
            "state_fingerprint.relation_comments.complete",
            "state_fingerprint.column_comments.start",
            "state_fingerprint.column_comments.complete",
            "state_fingerprint.state_hash.start",
            "state_fingerprint.state_hash.complete",
        ],
    )
    timing_steps = _state_fingerprint_timing_steps(output)
    assert set(timing_steps) >= {
        "enums",
        "relations",
        "columns",
        "constraints",
        "triggers",
        "functions",
        "views",
        "indexes",
        "relation_comments",
        "column_comments",
        "state_hash",
    }


def test_view_fingerprint_rows_preserve_prior_shape_and_order(monkeypatch) -> None:
    def _fake_fetchall(conn, statement: str, params: tuple = ()) -> list[tuple]:
        del conn
        if "as viewname" in statement and "pg_get_viewdef" not in statement:
            return [("app", "alpha_view", 11), ("app", "beta_view", 12)]
        if "pg_get_viewdef(%s::oid)" in statement:
            definitions = {11: "select 1", 12: "select 2"}
            return [(definitions[params[0]],)]
        return []

    monkeypatch.setattr(baseline_v2_cutover.baseline_v2, "_fetchall", _fake_fetchall)

    rows = baseline_v2_cutover._view_fingerprint_rows(object())

    assert rows == [
        ("app", "alpha_view", "select 1"),
        ("app", "beta_view", "select 2"),
    ]


def test_state_fingerprint_records_views_failure_checkpoint(capsys, monkeypatch) -> None:
    def _fake_fetchall(conn, statement: str, params: tuple = ()) -> list[tuple]:
        del conn
        if "as viewname" in statement and "pg_get_viewdef" not in statement:
            return [
                ("app", "healthy_view", 201),
                ("app", "broken-view", 202),
            ]
        if "pg_get_viewdef(%s::oid)" in statement and params == (201,):
            return [("select 1",)]
        if "pg_get_viewdef(%s::oid)" in statement and params == (202,):
            raise RuntimeError("view lookup failed")
        return []

    monkeypatch.setattr(baseline_v2_cutover.baseline_v2, "_fetchall", _fake_fetchall)

    with pytest.raises(RuntimeError, match="view lookup failed"):
        baseline_v2_cutover._state_fingerprint(object())

    checkpoints = _checkpoint_names(capsys.readouterr().out)
    _assert_checkpoint_order(
        checkpoints,
        [
            "state_fingerprint.views.start",
            "state_fingerprint.views.list.start",
            "state_fingerprint.views.list.complete",
            "state_fingerprint.views.view.healthy_view.start",
            "state_fingerprint.views.view.healthy_view.complete",
            "state_fingerprint.views.view.broken_view.start",
            "state_fingerprint.views.view.broken_view.fail",
            "state_fingerprint.views.fail",
        ],
    )


def test_current_release_cutover_promotes_terminal_previous_slot() -> None:
    entries = _lock_entries()
    pre_release_slot = entries[-2]
    release_slot = entries[-1]

    assert pre_release_slot["slot"] == len(entries) - 1
    assert release_slot["slot"] == len(entries)
    assert release_slot["filename"] == entries[-1]["filename"]
    assert isinstance(release_slot["filename"], str) and release_slot["filename"].startswith("V2_")
    assert isinstance(release_slot["post_state_hash"], str)
    assert len(release_slot["post_state_hash"]) == 64

    plan = baseline_v2_cutover._build_cutover_plan(
        entries,
        {
            "state_hash": pre_release_slot["post_state_hash"],
            "counts": pre_release_slot["post_counts"],
        },
    )

    assert plan["action"] == "apply"
    assert plan["current_slot"]["slot"] == len(entries) - 1
    assert plan["target_slot"]["slot"] == len(entries)
    assert plan["artifact_slot"]["slot"] == len(entries)
    assert plan["applied_slot"]["filename"] == entries[-1]["filename"]


def test_cutover_plan_would_handle_hypothetical_24_to_25() -> None:
    entries = _lock_entries()
    final_slot = len(entries)
    hypothetical_entries = [
        *entries,
        {
            "slot": final_slot + 1,
            "filename": f"V2_{final_slot + 1:04d}_hypothetical.sql",
            "path": f"backend/supabase/baseline_v2_slots/V2_{final_slot + 1:04d}_hypothetical.sql",
            "sha256": "f" * 64,
            "post_state_hash": "e" * 64,
            "post_counts": {
                **entries[-1]["post_counts"],
                "tables": entries[-1]["post_counts"]["tables"] + 1,
            },
        },
    ]
    plan = baseline_v2_cutover._build_cutover_plan(
        hypothetical_entries,
        {
            "state_hash": entries[-1]["post_state_hash"],
            "counts": entries[-1]["post_counts"],
        },
    )

    assert plan["action"] == "apply"
    assert plan["current_slot"]["slot"] == final_slot
    assert plan["target_slot"]["slot"] == final_slot + 1
    assert plan["artifact_slot"]["slot"] == final_slot + 1
    assert plan["applied_slot"]["filename"] == f"V2_{final_slot + 1:04d}_hypothetical.sql"


def test_cutover_plan_rejects_db_not_at_an_exact_lock_slot() -> None:
    entries = _lock_entries()

    with pytest.raises(
        baseline_v2_cutover.BaselineV2CutoverError,
        match="does not match any accepted lock slot state",
    ):
        baseline_v2_cutover._build_cutover_plan(
            entries,
            {
                "state_hash": "deadbeef" * 8,
                "counts": dict(entries[-1]["post_counts"]),
            },
        )


def test_cutover_plan_rejects_more_than_one_unapplied_slot_gap() -> None:
    entries = _lock_entries()
    stale_entry = entries[-3]

    with pytest.raises(
        baseline_v2_cutover.BaselineV2CutoverError,
        match="more than one unapplied slot",
    ):
        baseline_v2_cutover._build_cutover_plan(
            entries,
            {
                "state_hash": stale_entry["post_state_hash"],
                "counts": stale_entry["post_counts"],
            },
        )


def test_local_cutover_plan_rejects_more_than_one_unapplied_slot_gap() -> None:
    entries = _lock_entries()
    stale_entry = entries[-3]

    with pytest.raises(
        baseline_v2_cutover.BaselineV2CutoverError,
        match="local DB is at slot",
    ):
        baseline_v2_cutover._build_cutover_plan(
            entries,
            {
                "state_hash": stale_entry["post_state_hash"],
                "counts": stale_entry["post_counts"],
            },
            database_label="local DB",
        )


def test_local_cutover_rejects_non_local_database() -> None:
    with pytest.raises(
        baseline_v2_cutover.baseline_v2.BaselineV2Error,
        match="local-only",
    ):
        baseline_v2_cutover.run_local_cutover(
            "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted"
        )


def test_run_cutover_returns_production_result_after_runtime_verification(
    monkeypatch,
) -> None:
    lock = _load_lock()
    entries = _lock_entries()
    final_entry = entries[-1]
    plan = {
        "action": "noop",
        "current_slot": final_entry,
        "target_slot": final_entry,
        "artifact_slot": final_entry,
        "applied_slot": None,
        "lineage_name": "clean",
    }
    db_phase = {
        "plan": plan,
        "applied_slots": [],
        "pre_state": {
            "state_hash": final_entry["post_state_hash"],
            "counts": final_entry["post_counts"],
        },
        "post_state": {
            "state_hash": final_entry["post_state_hash"],
            "counts": final_entry["post_counts"],
        },
        "existing_tables": ["app.media_assets"],
        "changed_existing_tables": {},
        "new_tables": [],
        "new_table_counts": {},
        "session_timeout_proof": {"startup_options_effective": True},
        "transaction_timeout_proof": None,
    }

    monkeypatch.setenv("RELEASE_COMMAND", "1")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(baseline_v2_cutover, "load_env", lambda: None)
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_run_with_timeout",
        lambda operation, timeout_seconds, callback: callback(),
    )
    captured_db_phase: dict[str, object] = {}

    def _fake_db_phase(url, slot_entries, *, database_label, alternate_lineages):
        captured_db_phase["url"] = url
        captured_db_phase["slot_entries"] = slot_entries
        captured_db_phase["database_label"] = database_label
        captured_db_phase["alternate_lineages"] = alternate_lineages
        return db_phase

    monkeypatch.setattr(
        baseline_v2_cutover,
        "_run_db_cutover_phase",
        _fake_db_phase,
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_verify_runtime_with_cutover_timeouts",
        lambda url: {
            "schema_hash": lock["schema_verification"]["expected_schema_hash"],
            "counts": lock["schema_verification"]["expected_counts"],
            "profile": "hosted_supabase",
            "state": "verified",
            "timeout_guc_proof": {"checked": True},
        },
    )

    result = baseline_v2_cutover.run_cutover(
        "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted"
    )

    assert result["action"] == "noop"
    assert result["current_slot"] == final_entry["slot"]
    assert result["target_slot"] == final_entry["slot"]
    assert result["applied_slots"] == []
    assert result["lineage_name"] == "clean"
    assert result["runtime_state"] == "verified"
    assert captured_db_phase["url"] == (
        "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted"
    )
    assert captured_db_phase["slot_entries"] == entries
    assert captured_db_phase["database_label"] == "production DB"
    assert captured_db_phase["alternate_lineages"]


def test_cutover_module_import_visibility_checkpoints_are_early() -> None:
    source = (ROOT / "backend" / "bootstrap" / "baseline_v2_cutover.py").read_text(
        encoding="utf-8"
    )

    assert source.index("module_exec_start") < source.index("import hashlib")
    assert source.index("module_import_complete") < source.index(
        "class BaselineV2CutoverError"
    )


def test_main_emits_main_entry_before_release_guard_failure(capsys, monkeypatch) -> None:
    monkeypatch.delenv("RELEASE_COMMAND", raising=False)

    assert baseline_v2_cutover.main() == 1

    output = capsys.readouterr().out
    names = _checkpoint_names(output)
    _assert_checkpoint_order(
        names,
        [
            "main_entry",
            "release_command_wrapper_start",
            "run_cutover_entry",
            "release_guard_start",
            "final_state_stop_before_exit",
        ],
    )
    assert "release_guard_ok" not in names
    assert "BASELINE_V2_CUTOVER_STATUS=FAIL" in output
    assert "FINAL_STATE=STOP" in output


def test_run_cutover_emits_guard_env_db_url_and_runtime_checkpoints(
    capsys,
    monkeypatch,
) -> None:
    lock = _load_lock()
    entries = _lock_entries()
    final_entry = entries[-1]
    db_phase = {
        "plan": {
            "action": "noop",
            "current_slot": final_entry,
            "target_slot": final_entry,
            "artifact_slot": final_entry,
            "applied_slot": None,
        },
        "applied_slots": [],
        "pre_state": {
            "state_hash": final_entry["post_state_hash"],
            "counts": final_entry["post_counts"],
        },
        "post_state": {
            "state_hash": final_entry["post_state_hash"],
            "counts": final_entry["post_counts"],
        },
        "existing_tables": [],
        "changed_existing_tables": {},
        "new_tables": [],
        "new_table_counts": {},
        "session_timeout_proof": {"startup_options_effective": True},
        "transaction_timeout_proof": None,
    }

    monkeypatch.setenv("RELEASE_COMMAND", "1")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(baseline_v2_cutover, "load_env", lambda: None)
    monkeypatch.setattr(
        baseline_v2_cutover.baseline_v2,
        "verify_v2_lock",
        lambda: lock,
    )
    monkeypatch.setattr(
        baseline_v2_cutover.baseline_v2,
        "_database_url",
        lambda database_url=None: (
            "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted"
        ),
    )
    monkeypatch.setattr(
        baseline_v2_cutover.baseline_v2,
        "validate_runtime_database_url",
        lambda url: None,
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_run_with_timeout",
        lambda operation, timeout_seconds, callback: callback(),
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_run_db_cutover_phase",
        lambda url, slot_entries, *, database_label, alternate_lineages: db_phase,
    )
    monkeypatch.setattr(
        baseline_v2_cutover.baseline_v2,
        "verify_v2_runtime",
        lambda **kwargs: {
            "schema_hash": lock["schema_verification"]["expected_schema_hash"],
            "counts": lock["schema_verification"]["expected_counts"],
            "profile": "hosted_supabase",
            "state": "verified",
            "timeout_guc_proof": {"checked": True},
        },
    )

    result = baseline_v2_cutover.run_cutover()

    names = _checkpoint_names(capsys.readouterr().out)
    _assert_checkpoint_order(
        names,
        [
            "run_cutover_entry",
            "release_guard_start",
            "release_guard_ok",
            "env_load_start",
            "env_load_ok",
            "app_env_check_ok",
            "db_url_lookup_start",
            "db_url_lookup_ok",
            "db_url_validate_start",
            "db_url_validate_ok",
            "db_cutover_phase_start",
            "db_cutover_phase_enter",
            "runtime_verification_start",
            "runtime_verification_enter",
            "runtime_verify.enter",
            "runtime_verify.exit",
            "runtime_verification_complete",
        ],
    )
    assert result["runtime_state"] == "verified"


def test_cutover_main_requires_release_command(monkeypatch) -> None:
    monkeypatch.delenv("RELEASE_COMMAND", raising=False)

    with pytest.raises(
        baseline_v2_cutover.BaselineV2CutoverError,
        match="release-command-only",
    ):
        baseline_v2_cutover._assert_release_machine()


def test_list_existing_app_tables_never_sends_percent_i_placeholders(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def _fake_fetchall(conn, query: str, params: tuple = ()) -> list[tuple[str, str]]:
        captured["query"] = query
        captured["params"] = params
        return [("app", "courses"), ("app", "course_families")]

    monkeypatch.setattr(baseline_v2_cutover.baseline_v2, "_fetchall", _fake_fetchall)

    tables = baseline_v2_cutover._list_existing_app_tables(conn=object())

    assert tables == ["app.courses", "app.course_families"]
    assert "%I" not in str(captured["query"])
    assert captured["params"] == ()


def test_qualified_table_count_uses_psycopg_composable_sql() -> None:
    captured: dict[str, object] = {}

    class _FakeCursor:
        def execute(self, query, params=None) -> None:
            captured["query"] = query
            captured["params"] = params

        def fetchone(self):
            return (7,)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    class _FakeConnection:
        def cursor(self):
            return _FakeCursor()

    count = baseline_v2_cutover._qualified_table_count(_FakeConnection(), "app.course_families")

    assert count == 7
    assert isinstance(captured["query"], sql.Composed)
    assert captured["params"] is None


def test_slot_87_partitions_expected_enrollment_access_reconciliation_change() -> None:
    slot_entry = {
        "filename": "V2_0087_enrollment_lesson_access_catchup_reconciliation.sql"
    }
    allowed, unexpected = (
        baseline_v2_cutover._partition_allowed_existing_table_row_count_changes(
            slot_entry,
            {
                "app.enrollment_lesson_access": {"before": 3756, "after": 3757},
                "app.lesson_completions": {"before": 10, "after": 11},
            },
        )
    )

    assert allowed == {
        "app.enrollment_lesson_access": {"before": 3756, "after": 3757}
    }
    assert unexpected == {
        "app.lesson_completions": {"before": 10, "after": 11}
    }


def test_slot_87_still_rejects_enrollment_access_row_count_decrease() -> None:
    slot_entry = {
        "filename": "V2_0087_enrollment_lesson_access_catchup_reconciliation.sql"
    }
    allowed, unexpected = (
        baseline_v2_cutover._partition_allowed_existing_table_row_count_changes(
            slot_entry,
            {"app.enrollment_lesson_access": {"before": 3757, "after": 3756}},
        )
    )

    assert allowed == {}
    assert unexpected == {
        "app.enrollment_lesson_access": {"before": 3757, "after": 3756}
    }


def test_cutover_connect_sets_libpq_and_session_timeouts(monkeypatch) -> None:
    captured: dict[str, object] = {}
    sentinel = object()

    def _fake_connect(url: str, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return sentinel

    monkeypatch.setattr(baseline_v2_cutover.baseline_v2.psycopg, "connect", _fake_connect)

    result = baseline_v2_cutover._connect_with_cutover_timeouts(
        "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted"
    )

    assert result is sentinel
    assert captured["connect_timeout"] == baseline_v2_cutover.CUTOVER_CONNECT_TIMEOUT_SECONDS
    assert "autocommit" not in captured
    options = str(captured["options"])
    assert f"statement_timeout={baseline_v2_cutover.CUTOVER_STATEMENT_TIMEOUT_MS}" in options
    assert f"lock_timeout={baseline_v2_cutover.CUTOVER_LOCK_TIMEOUT_MS}" in options
    assert (
        f"idle_in_transaction_session_timeout="
        f"{baseline_v2_cutover.CUTOVER_IDLE_TRANSACTION_TIMEOUT_MS}"
    ) in options
    assert "default_transaction_read_only" not in options


def test_prestate_fingerprint_connect_uses_autocommit_for_idle_timeout_safety(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    sentinel = object()

    def _fake_connect(url: str, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return sentinel

    monkeypatch.setattr(baseline_v2_cutover.baseline_v2.psycopg, "connect", _fake_connect)

    result = baseline_v2_cutover._connect_with_prestate_fingerprint_timeouts(
        "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted"
    )

    assert result is sentinel
    assert captured["connect_timeout"] == baseline_v2_cutover.CUTOVER_CONNECT_TIMEOUT_SECONDS
    assert captured["autocommit"] is True
    options = str(captured["options"])
    assert (
        "statement_timeout="
        f"{baseline_v2_cutover.CUTOVER_READONLY_STATEMENT_TIMEOUT_MS}"
    ) in options
    assert f"lock_timeout={baseline_v2_cutover.CUTOVER_READONLY_LOCK_TIMEOUT_MS}" in options
    assert (
        "idle_in_transaction_session_timeout"
        not in options
    )
    assert "default_transaction_read_only" not in options


def test_stepwise_cutover_emits_prestate_observability_checkpoints(
    capsys,
    monkeypatch,
) -> None:
    events: list[str] = []
    pre_state = {"state_hash": "a" * 64, "counts": {"tables": 1}}
    slot_entry = {
        "slot": 79,
        "filename": "V2_0079.sql",
        "path": "backend/supabase/baseline_v2_slots/V2_0079.sql",
        "sha256": "b" * 64,
        "post_state_hash": "c" * 64,
        "post_counts": {"tables": 2},
    }

    class _FakeConnection:
        def execute(self, query, params=None):
            events.append("controller.lock" if "pg_advisory_lock" in str(query) else "controller.unlock")
            return self

        def commit(self):
            events.append("controller.commit")

        def rollback(self):
            events.append("controller.rollback")

        def __enter__(self):
            events.append("connect.enter")
            return self

        def __exit__(self, exc_type, exc, tb):
            events.append("connect.exit")
            return False

    def _fake_connect(url: str):
        events.append("connect.call")
        return _FakeConnection()

    def _fake_read_schema_state(conn):
        events.append("read_schema_state")
        return pre_state

    def _fake_build_stepwise_cutover_windows(entries, state, **kwargs):
        events.append("build_windows")
        assert entries == [slot_entry]
        assert state == pre_state
        return [[slot_entry]]

    def _fake_run_db_cutover_phase(url, window, *, database_label):
        events.append("run_phase")
        return {
            "plan": {
                "action": "noop",
                "current_slot": slot_entry,
                "target_slot": slot_entry,
                "artifact_slot": slot_entry,
                "applied_slot": None,
                "lineage_name": "clean",
            },
            "applied_slots": [],
            "pre_state": pre_state,
            "post_state": pre_state,
            "existing_tables": [],
            "changed_existing_tables": {},
            "new_tables": [],
            "new_table_counts": {},
            "session_timeout_proof": {"checked": True},
            "transaction_timeout_proof": None,
        }

    monkeypatch.setattr(
        baseline_v2_cutover,
        "_connect_with_prestate_fingerprint_timeouts",
        _fake_connect,
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_enforce_effective_prestate_timeouts",
        lambda conn: {"scope": "prestate_autocommit"},
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_read_schema_state",
        _fake_read_schema_state,
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_build_stepwise_cutover_windows",
        _fake_build_stepwise_cutover_windows,
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_run_db_cutover_phase",
        _fake_run_db_cutover_phase,
    )

    result = baseline_v2_cutover._run_stepwise_db_cutover_phase(
        "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted",
        [slot_entry],
    )

    output = capsys.readouterr().out
    _assert_checkpoint_order(
        _checkpoint_names(output),
        [
            "db_prestate_connect_start",
            "db_prestate_connect_ok",
            "db_prestate_read_schema_state_start",
            "db_prestate_read_schema_state_complete",
            "db_prestate_build_windows_start",
            "db_prestate_build_windows_complete",
        ],
    )
    assert "DB_PRESTATE_CONNECT_SECONDS=" in output
    assert "DB_PRESTATE_SCHEMA_READ_SECONDS=" in output
    assert "DB_PRESTATE_WINDOW_BUILD_SECONDS=" in output
    assert events == [
        "connect.call",
        "connect.enter",
        "controller.lock",
        "read_schema_state",
        "controller.commit",
        "controller.unlock",
        "controller.commit",
        "connect.exit",
        "build_windows",
        "run_phase",
    ]
    assert result["plan"]["artifact_slot"] == slot_entry
    assert baseline_v2_cutover._last_progress_checkpoint() == (
        "db_prestate_build_windows_complete"
    )


def test_db_cutover_reads_prestate_on_autocommit_connection_before_transaction(
    monkeypatch,
) -> None:
    events: list[str] = []
    pre_state = {"state_hash": "a" * 64, "counts": {"tables": 1}}
    post_state = {"state_hash": "b" * 64, "counts": {"tables": 2}}
    slot_entry = {
        "slot": 80,
        "filename": "V2_0080.sql",
        "path": "backend/supabase/baseline_v2_slots/V2_0080.sql",
        "sha256": "c" * 64,
        "post_state_hash": post_state["state_hash"],
        "post_counts": post_state["counts"],
    }

    class _FakeConnection:
        def execute(self, query, params=None):
            events.append("controller.lock" if "pg_advisory_lock" in str(query) else "controller.unlock")
            return self

        def commit(self):
            events.append("controller.commit")

        def rollback(self):
            events.append("controller.rollback")

        def __init__(self) -> None:
            self._autocommit = True

        @property
        def autocommit(self) -> bool:
            return self._autocommit

        @autocommit.setter
        def autocommit(self, value: bool) -> None:
            events.append(f"autocommit={value}")
            self._autocommit = value

        def __enter__(self):
            events.append("connect.enter")
            return self

        def __exit__(self, exc_type, exc, tb):
            events.append("connect.exit")
            return False

        def transaction(self):
            if self.autocommit:
                raise AssertionError("mutation transaction must disable autocommit first")
            return _FakeTransaction()

    class _FakeTransaction:
        def __enter__(self):
            events.append("transaction.enter")
            return self

        def __exit__(self, exc_type, exc, tb):
            events.append("transaction.exit")
            return False

    monkeypatch.setattr(
        baseline_v2_cutover,
        "_connect_with_prestate_fingerprint_timeouts",
        lambda url: events.append("connect.call") or _FakeConnection(),
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_enforce_effective_prestate_timeouts",
        lambda conn: events.append("prestate.timeouts") or {"scope": "prestate"},
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_enforce_effective_session_timeouts",
        lambda conn: events.append("mutation.session_timeouts") or {"scope": "session"},
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_read_schema_state",
        lambda conn: events.append(f"read_state:{conn.__class__.__name__}") or pre_state,
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_build_cutover_plan",
        lambda *args, **kwargs: events.append("build_plan")
        or {
            "action": "apply",
            "current_slot": slot_entry,
            "target_slot": slot_entry,
            "artifact_slot": slot_entry,
            "applied_slot": slot_entry,
        },
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_list_existing_app_tables",
        lambda conn: events.append("list_tables") or [],
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_table_counts",
        lambda conn, relations: events.append("count_tables") or {},
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_enforce_effective_transaction_timeouts",
        lambda conn: events.append("transaction.timeouts") or {"scope": "transaction"},
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_apply_cutover_slot",
        lambda conn, entry: events.append("slot.apply") or post_state,
    )

    phase = baseline_v2_cutover._run_db_cutover_phase(
        "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted",
        [slot_entry],
    )

    assert phase["prestate_timeout_proof"] == {"scope": "prestate"}
    assert phase["session_timeout_proof"] == {"scope": "session"}
    assert phase["transaction_timeout_proof"] == {"scope": "transaction"}
    assert events.index("read_state:_FakeConnection") < events.index("build_plan")
    assert events.index("build_plan") < events.index("autocommit=False")
    assert events.index("autocommit=False") < events.index("transaction.enter")
    assert events.index("transaction.timeouts") < events.index("slot.apply")


def test_cutover_runtime_verification_uses_bounded_connect_options_without_session_readonly(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}

    def _fake_verify_v2_runtime(**kwargs):
        captured.update(kwargs)
        return {"state": "verified"}

    monkeypatch.setattr(
        baseline_v2_cutover.baseline_v2,
        "verify_v2_runtime",
        _fake_verify_v2_runtime,
    )

    status = baseline_v2_cutover._verify_runtime_with_cutover_timeouts(
        "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted"
    )

    assert status == {"state": "verified"}
    assert captured["database_url"] == "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted"
    assert captured["connect_timeout"] == baseline_v2_cutover.CUTOVER_CONNECT_TIMEOUT_SECONDS
    options = str(captured["connect_options"])
    assert "default_transaction_read_only" not in options
    assert (
        "statement_timeout="
        f"{baseline_v2_cutover.CUTOVER_RUNTIME_VERIFY_STATEMENT_TIMEOUT_MS}"
    ) in options
    assert f"lock_timeout={baseline_v2_cutover.CUTOVER_RUNTIME_VERIFY_LOCK_TIMEOUT_MS}" in options
    assert (
        "idle_in_transaction_session_timeout="
        f"{baseline_v2_cutover.CUTOVER_RUNTIME_VERIFY_IDLE_TRANSACTION_TIMEOUT_MS}"
    ) in options
    assert callable(captured["progress"])


def test_cutover_apply_timeout_window_is_longer_than_runtime_probe() -> None:
    assert baseline_v2_cutover.CUTOVER_STATEMENT_TIMEOUT_MS > (
        baseline_v2_cutover.CUTOVER_RUNTIME_VERIFY_STATEMENT_TIMEOUT_MS
    )
    assert baseline_v2_cutover.CUTOVER_LOCK_TIMEOUT_MS > (
        baseline_v2_cutover.CUTOVER_RUNTIME_VERIFY_LOCK_TIMEOUT_MS
    )
    assert baseline_v2_cutover.CUTOVER_IDLE_TRANSACTION_TIMEOUT_MS > (
        baseline_v2_cutover.CUTOVER_RUNTIME_VERIFY_IDLE_TRANSACTION_TIMEOUT_MS
    )
    assert baseline_v2_cutover.CUTOVER_STATEMENT_TIMEOUT_MS > (
        baseline_v2_cutover.CUTOVER_LOCK_TIMEOUT_MS
    )
    assert baseline_v2_cutover.CUTOVER_DB_PHASE_TIMEOUT_SECONDS > (
        baseline_v2_cutover.CUTOVER_STATEMENT_TIMEOUT_MS / 1000
    )
    assert baseline_v2_cutover.CUTOVER_TOTAL_TIMEOUT_SECONDS > (
        baseline_v2_cutover.CUTOVER_DB_PHASE_TIMEOUT_SECONDS
        + baseline_v2_cutover.CUTOVER_RUNTIME_VERIFY_TIMEOUT_SECONDS
    )


def test_cutover_runtime_verification_progress_emits_ordered_checkpoints(
    capsys,
    monkeypatch,
) -> None:
    def _fake_verify_v2_runtime(**kwargs):
        progress = kwargs["progress"]
        progress("runtime_verify.lock_verify.start", None)
        progress("runtime_verify.lock_verify.complete", 0.125)
        return {"state": "verified", "schema_hash": "hash", "counts": {}}

    monkeypatch.setattr(
        baseline_v2_cutover.baseline_v2,
        "verify_v2_runtime",
        _fake_verify_v2_runtime,
    )

    status = baseline_v2_cutover._verify_runtime_with_cutover_timeouts(
        "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted"
    )

    output = capsys.readouterr().out
    names = _checkpoint_names(output)
    _assert_checkpoint_order(
        names,
        [
            "runtime_verification_enter",
            "runtime_verify.enter",
            "runtime_verify.lock_verify.start",
            "runtime_verify.lock_verify.complete",
            "runtime_verify.exit",
        ],
    )
    assert status["state"] == "verified"
    assert (
        "BASELINE_V2_CUTOVER_RUNTIME_VERIFY_STEP="
        "runtime_verify.lock_verify.complete"
    ) in output
    assert "BASELINE_V2_CUTOVER_RUNTIME_VERIFY_ELAPSED_SECONDS=0.125000" in output


def test_cutover_runtime_verification_failure_records_failing_step(
    capsys,
    monkeypatch,
) -> None:
    class _FakeDatabaseClosed(Exception):
        sqlstate = "EDBHANDLEREXITED"

    def _fake_verify_v2_runtime(**kwargs):
        progress = kwargs["progress"]
        progress("runtime_verify.schema_fingerprint.views.start", None)
        progress("runtime_verify.schema_fingerprint.views.fail", 0.456)
        raise _FakeDatabaseClosed("connection to database closed")

    monkeypatch.setattr(
        baseline_v2_cutover.baseline_v2,
        "verify_v2_runtime",
        _fake_verify_v2_runtime,
    )

    with pytest.raises(_FakeDatabaseClosed) as exc_info:
        baseline_v2_cutover._verify_runtime_with_cutover_timeouts(
            "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted"
        )

    output = capsys.readouterr().out
    assert exc_info.value.sqlstate == "EDBHANDLEREXITED"
    assert baseline_v2_cutover._last_progress_checkpoint() == (
        "runtime_verify.schema_fingerprint.views.fail"
    )
    assert (
        "BASELINE_V2_CUTOVER_RUNTIME_VERIFY_LAST_STEP="
        "runtime_verify.schema_fingerprint.views.fail"
    ) in output


def test_cutover_runtime_verification_progress_does_not_log_database_url_secrets(
    capsys,
    monkeypatch,
) -> None:
    database_url = (
        "postgresql://postgres:person-a9ffe7c8@example.invalid:5432/aveli_hosted"
    )

    monkeypatch.setattr(
        baseline_v2_cutover.baseline_v2,
        "verify_v2_runtime",
        lambda **kwargs: {"state": "verified"},
    )

    assert baseline_v2_cutover._verify_runtime_with_cutover_timeouts(database_url) == {
        "state": "verified"
    }

    output = capsys.readouterr().out
    assert "supersecret" not in output
    assert database_url not in output


def test_run_with_timeout_fails_fast_for_hanging_operation() -> None:
    def _hang():
        time.sleep(1)

    with pytest.raises(baseline_v2_cutover.BaselineV2CutoverTimeout) as exc_info:
        baseline_v2_cutover._run_with_timeout("db_connect", 0.01, _hang)

    assert exc_info.value.operation == "db_connect"
    assert exc_info.value.timeout_seconds == 0.01
    assert exc_info.value.timeout_kind == "wall_clock"
    assert exc_info.value.progress_checkpoint is not None


def test_run_with_timeout_maps_database_timeout_sqlstate() -> None:
    class _FakePostgresTimeout(Exception):
        sqlstate = "57014"

    baseline_v2_cutover._set_progress_checkpoint("runtime_verification.started")

    def _raise_timeout():
        raise _FakePostgresTimeout("canceling statement due to statement timeout")

    with pytest.raises(baseline_v2_cutover.BaselineV2CutoverTimeout) as exc_info:
        baseline_v2_cutover._run_with_timeout("runtime_verification", 1, _raise_timeout)

    assert exc_info.value.operation == "runtime_verification"
    assert exc_info.value.timeout_kind == "database"
    assert exc_info.value.sqlstate == "57014"
    assert "statement timeout" in str(exc_info.value.db_message)
    assert exc_info.value.progress_checkpoint == "runtime_verification.started"


def test_session_timeout_proof_accepts_startup_options_without_fallback(monkeypatch) -> None:
    expected = {
        "statement_timeout": "4min",
        "lock_timeout": "2min",
        "idle_in_transaction_session_timeout": "5min",
    }
    monkeypatch.setattr(baseline_v2_cutover, "_read_timeout_gucs", lambda conn: expected)
    fallback_calls: list[str] = []
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_apply_session_timeout_fallback",
        lambda conn, expected_gucs=None: fallback_calls.append("applied"),
    )

    proof = baseline_v2_cutover._enforce_effective_session_timeouts(object())

    assert proof["startup_options_effective"] is True
    assert proof["session_fallback_applied"] is False
    assert fallback_calls == []
    assert proof["after"] == expected


def test_session_timeout_proof_applies_fallback_when_startup_options_ignored(monkeypatch) -> None:
    snapshots = iter(
        [
            {
                "statement_timeout": "2min",
                "lock_timeout": "0",
                "idle_in_transaction_session_timeout": "0",
            },
            {
                "statement_timeout": "4min",
                "lock_timeout": "2min",
                "idle_in_transaction_session_timeout": "5min",
            },
        ]
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_read_timeout_gucs",
        lambda conn: next(snapshots),
    )
    fallback_calls: list[str] = []
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_apply_session_timeout_fallback",
        lambda conn, expected_gucs=None: fallback_calls.append("applied"),
    )

    proof = baseline_v2_cutover._enforce_effective_session_timeouts(object())

    assert proof["startup_options_effective"] is False
    assert proof["session_fallback_applied"] is True
    assert fallback_calls == ["applied"]
    assert proof["after_ms"]["statement_timeout"] == baseline_v2_cutover.CUTOVER_STATEMENT_TIMEOUT_MS
    assert proof["after_ms"]["lock_timeout"] == baseline_v2_cutover.CUTOVER_LOCK_TIMEOUT_MS
    assert proof["after_ms"]["idle_in_transaction_session_timeout"] == (
        baseline_v2_cutover.CUTOVER_IDLE_TRANSACTION_TIMEOUT_MS
    )


def test_session_timeout_proof_fails_closed_when_fallback_is_ineffective(monkeypatch) -> None:
    snapshots = iter(
        [
            {
                "statement_timeout": "2min",
                "lock_timeout": "0",
                "idle_in_transaction_session_timeout": "0",
            },
            {
                "statement_timeout": "2min",
                "lock_timeout": "0",
                "idle_in_transaction_session_timeout": "0",
            },
        ]
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_read_timeout_gucs",
        lambda conn: next(snapshots),
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_apply_session_timeout_fallback",
        lambda conn, expected_gucs=None: None,
    )

    with pytest.raises(
        baseline_v2_cutover.BaselineV2CutoverError,
        match="not enforced after session fallback",
    ):
        baseline_v2_cutover._enforce_effective_session_timeouts(object())


def test_transaction_timeout_guards_are_enforced_before_slot_apply(
    capsys,
    monkeypatch,
) -> None:
    events: list[str] = []
    slot_entry = {
        "slot": 62,
        "filename": "V2_0062.sql",
        "path": "backend/supabase/baseline_v2_slots/V2_0062.sql",
        "sha256": "a" * 64,
        "post_state_hash": "b" * 64,
        "post_counts": {"tables": 1},
    }

    class _FakeTransaction:
        def __enter__(self):
            events.append("transaction.enter")
            return self

        def __exit__(self, exc_type, exc, tb):
            events.append("transaction.exit")
            return False

    class _FakeConnection:
        def execute(self, query, params=None):
            events.append("controller.lock" if "pg_advisory_lock" in str(query) else "controller.unlock")
            return self

        def commit(self):
            events.append("controller.commit")

        def rollback(self):
            events.append("controller.rollback")

        def __enter__(self):
            events.append("connect.enter")
            return self

        def __exit__(self, exc_type, exc, tb):
            events.append("connect.exit")
            return False

        def transaction(self):
            return _FakeTransaction()

    def _fake_connect(url: str, **kwargs):
        events.append("connect.call")
        return _FakeConnection()

    monkeypatch.setattr(
        baseline_v2_cutover.baseline_v2.psycopg,
        "connect",
        _fake_connect,
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_enforce_effective_session_timeouts",
        lambda conn: {"startup_options_effective": True},
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_enforce_effective_prestate_timeouts",
        lambda conn: {"scope": "prestate_autocommit"},
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_read_schema_state",
        lambda conn: {"state_hash": "x" * 64, "counts": {"tables": 1}},
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_build_cutover_plan",
        lambda *args, **kwargs: {
            "action": "apply",
            "current_slot": slot_entry,
            "target_slot": slot_entry,
            "artifact_slot": slot_entry,
            "applied_slot": slot_entry,
        },
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_list_existing_app_tables",
        lambda conn: [],
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_table_counts",
        lambda conn, relations: {},
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_enforce_effective_transaction_timeouts",
        lambda conn: events.append("transaction.guc.enforced") or {"scope": "transaction"},
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_apply_cutover_slot",
        lambda conn, entry: events.append("slot.apply") or {"state_hash": "y" * 64, "counts": {"tables": 1}},
    )

    phase = baseline_v2_cutover._run_db_cutover_phase(
        "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted",
        [slot_entry],
    )

    assert events.index("transaction.guc.enforced") < events.index("slot.apply")
    assert phase["transaction_timeout_proof"] == {"scope": "transaction"}
    assert phase["plan"]["action"] == "apply"
    _assert_checkpoint_order(
        _checkpoint_names(capsys.readouterr().out),
        [
            "db_prestate_connect_attempt",
            "db_connect_ok",
            "transaction_commit_complete",
        ],
    )


def test_cutover_allows_slot_87_enrollment_access_reconciliation_row_increase(
    monkeypatch,
) -> None:
    slot_entry = {
        "slot": 87,
        "filename": "V2_0087_enrollment_lesson_access_catchup_reconciliation.sql",
        "path": (
            "backend/supabase/baseline_v2_slots/"
            "V2_0087_enrollment_lesson_access_catchup_reconciliation.sql"
        ),
        "sha256": "a" * 64,
        "post_state_hash": "b" * 64,
        "post_counts": {"tables": 85},
    }
    table_count_snapshots = iter(
        [
            {"app.enrollment_lesson_access": 3756},
            {"app.enrollment_lesson_access": 3757},
            {},
        ]
    )

    class _FakeTransaction:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    events = []

    class _FakeConnection:
        def execute(self, query, params=None):
            events.append("controller.lock" if "pg_advisory_lock" in str(query) else "controller.unlock")
            return self

        def commit(self):
            events.append("controller.commit")

        def rollback(self):
            events.append("controller.rollback")

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def transaction(self):
            return _FakeTransaction()

    monkeypatch.setattr(
        baseline_v2_cutover,
        "_connect_with_prestate_fingerprint_timeouts",
        lambda url: _FakeConnection(),
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_connect_with_cutover_timeouts",
        lambda url: _FakeConnection(),
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_enforce_effective_prestate_timeouts",
        lambda conn: {"scope": "prestate_autocommit"},
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_enforce_effective_session_timeouts",
        lambda conn: {"startup_options_effective": True},
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_read_schema_state",
        lambda conn: {"state_hash": "x" * 64, "counts": {"tables": 85}},
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_build_cutover_plan",
        lambda *args, **kwargs: {
            "action": "apply",
            "current_slot": slot_entry,
            "target_slot": slot_entry,
            "artifact_slot": slot_entry,
            "applied_slot": slot_entry,
        },
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_list_existing_app_tables",
        lambda conn: ["app.enrollment_lesson_access"],
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_table_counts",
        lambda conn, relations: next(table_count_snapshots),
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_enforce_effective_transaction_timeouts",
        lambda conn: {"scope": "transaction"},
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "_apply_cutover_slot",
        lambda conn, entry: {"state_hash": "b" * 64, "counts": {"tables": 85}},
    )

    phase = baseline_v2_cutover._run_db_cutover_phase(
        "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted",
        [slot_entry],
    )

    assert phase["changed_existing_tables"] == {}
    assert phase["allowed_existing_table_row_count_changes"] == {
        "app.enrollment_lesson_access": {"before": 3756, "after": 3757}
    }


def test_wall_clock_timeout_reports_last_progress_checkpoint() -> None:
    baseline_v2_cutover._set_progress_checkpoint("db_cutover.apply_slot")

    def _hang():
        time.sleep(1)

    with pytest.raises(baseline_v2_cutover.BaselineV2CutoverTimeout) as exc_info:
        baseline_v2_cutover._run_with_timeout("db_cutover_phase", 0.01, _hang)

    assert exc_info.value.timeout_kind == "wall_clock"
    assert exc_info.value.progress_checkpoint == "db_cutover.apply_slot"


def test_cutover_main_logs_timeout_failure(capsys, monkeypatch) -> None:
    def _hang():
        time.sleep(1)
        return {}

    monkeypatch.setattr(baseline_v2_cutover, "CUTOVER_TOTAL_TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(baseline_v2_cutover, "run_cutover", _hang)

    assert baseline_v2_cutover.main() == 1

    output = capsys.readouterr().out
    assert "BASELINE_V2_CUTOVER_STATUS=FAIL" in output
    assert "FAILURE=timeout" in output
    assert "TIMEOUT_OPERATION=release_command" in output
    assert "TIMEOUT_KIND=wall_clock" in output
    assert "LAST_PROGRESS_CHECKPOINT=" in output
    assert "BASELINE_V2_CUTOVER_CHECKPOINT=final_state_stop_before_exit" in output
    assert "FINAL_STATE=STOP" in output


def test_cutover_main_preserves_inner_db_timeout_operation(capsys, monkeypatch) -> None:
    def _raise_db_timeout():
        raise baseline_v2_cutover.BaselineV2CutoverTimeout(
            "db_cutover_phase",
            75,
            timeout_kind="database",
            sqlstate="55P03",
            db_message="canceling statement due to lock timeout",
            progress_checkpoint="db_cutover.transaction_guc_enforce_start",
        )

    monkeypatch.setattr(baseline_v2_cutover, "run_cutover", _raise_db_timeout)

    assert baseline_v2_cutover.main() == 1

    output = capsys.readouterr().out
    assert "FAILURE=timeout" in output
    assert "TIMEOUT_OPERATION=db_cutover_phase" in output
    assert "TIMEOUT_KIND=database" in output
    assert "TIMEOUT_SQLSTATE=55P03" in output
    assert (
        "LAST_PROGRESS_CHECKPOINT=db_cutover.transaction_guc_enforce_start"
        in output
    )
    assert "BASELINE_V2_CUTOVER_CHECKPOINT=final_state_stop_before_exit" in output
    assert "FINAL_STATE=STOP" in output


def test_cutover_main_success_emits_final_state_go_before_exit(
    capsys,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        baseline_v2_cutover,
        "run_cutover",
        _successful_main_result,
    )

    assert baseline_v2_cutover.main() == 0

    output = capsys.readouterr().out
    _assert_checkpoint_order(
        _checkpoint_names(output),
        [
            "main_entry",
            "release_command_wrapper_start",
            "final_state_go_before_exit",
        ],
    )
    assert "BASELINE_V2_CUTOVER_STATUS=PASS" in output
    assert "FINAL_STATE=GO" in output


def test_cutover_mechanism_contains_no_destructive_sql_of_its_own() -> None:
    source = (ROOT / "backend" / "bootstrap" / "baseline_v2_cutover.py").read_text(
        encoding="utf-8"
    ).lower()

    assert "delete from " not in source
    assert "truncate " not in source
    assert "drop table " not in source
    assert "drop schema " not in source
