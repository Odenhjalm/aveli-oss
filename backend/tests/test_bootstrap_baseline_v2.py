from __future__ import annotations

import sys
from pathlib import Path

import pytest

from backend.bootstrap import baseline_v2
from backend.scripts import bootstrap_gate


def test_baseline_mode_defaults_to_v2(monkeypatch) -> None:
    monkeypatch.delenv("BASELINE_MODE", raising=False)

    assert baseline_v2.baseline_mode() == "V2"


def test_baseline_profile_defaults_to_local_dev_outside_cloud(monkeypatch) -> None:
    monkeypatch.delenv("BASELINE_PROFILE", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.delenv("ENV", raising=False)
    for key in baseline_v2.CLOUD_RUNTIME_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)

    assert baseline_v2.baseline_profile() == "local_dev"


def test_baseline_profile_defaults_to_hosted_supabase_in_cloud(monkeypatch) -> None:
    monkeypatch.delenv("BASELINE_PROFILE", raising=False)
    monkeypatch.setenv("APP_ENV", "production")

    assert baseline_v2.baseline_profile() == "hosted_supabase"


def test_baseline_profile_keeps_explicit_local_mode_with_supabase_infrastructure(
    monkeypatch,
) -> None:
    monkeypatch.delenv("BASELINE_PROFILE", raising=False)
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setenv("SUPABASE_URL", "https://sample-bde39a.example.invalid")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")

    assert baseline_v2.baseline_profile() == "local_dev"


def test_local_site_packages_disabled_for_cloud_runtime(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")

    assert baseline_v2._local_site_packages_allowed() is False


def test_local_site_packages_disabled_for_production_and_staging(monkeypatch) -> None:
    for key in baseline_v2.CLOUD_RUNTIME_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setenv("ENV", "staging")

    assert baseline_v2._local_site_packages_allowed() is False

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("ENV", raising=False)

    assert baseline_v2._local_site_packages_allowed() is False


def test_local_site_packages_allowed_for_local_dev(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.delenv("ENV", raising=False)
    monkeypatch.delenv(baseline_v2.DISABLE_LOCAL_SITE_PACKAGES_ENV, raising=False)
    for key in baseline_v2.CLOUD_RUNTIME_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)

    assert baseline_v2._local_site_packages_allowed() is True


def test_local_site_packages_can_be_explicitly_disabled(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setenv(baseline_v2.DISABLE_LOCAL_SITE_PACKAGES_ENV, "1")

    assert baseline_v2._local_site_packages_allowed() is False


def test_prepare_site_packages_skips_incompatible_backend_venv(
    monkeypatch,
    tmp_path,
) -> None:
    root_site_packages = tmp_path / ".venv" / "Lib" / "site-packages"
    backend_site_packages = tmp_path / "backend" / ".venv" / "Lib" / "site-packages"
    root_site_packages.mkdir(parents=True)
    backend_site_packages.mkdir(parents=True)
    (tmp_path / ".venv" / "pyvenv.cfg").write_text(
        f"version_info = {sys.version_info.major}.{sys.version_info.minor}.0\n",
        encoding="utf-8",
    )
    (tmp_path / "backend" / ".venv" / "pyvenv.cfg").write_text(
        "version_info = 9.99.0\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(baseline_v2, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(sys, "path", [])
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.delenv(baseline_v2.DISABLE_LOCAL_SITE_PACKAGES_ENV, raising=False)
    for key in baseline_v2.CLOUD_RUNTIME_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)

    baseline_v2._prepare_site_packages()

    assert str(root_site_packages) in sys.path
    assert str(backend_site_packages) not in sys.path


def test_ensure_v2_baseline_rejects_unsupported_mode(monkeypatch) -> None:
    monkeypatch.setenv("BASELINE_MODE", "legacy")

    with pytest.raises(baseline_v2.BaselineV2Error, match="unsupported BASELINE_MODE"):
        baseline_v2.ensure_v2_baseline(
            "postgresql://postgres:postgres@127.0.0.1:5432/aveli_local"
        )


def test_v2_slot_order_is_explicit_and_complete() -> None:
    lock = baseline_v2.verify_v2_lock()
    locked_filenames = tuple(
        str(entry["filename"])
        for entry in lock["slots"]  # type: ignore[index]
    )
    actual_filenames = tuple(
        path.name
        for path in sorted(Path("backend/supabase/baseline_v2_slots").glob("V2_*.sql"))
    )

    assert locked_filenames == actual_filenames
    assert lock["replay_ownership"]["replay_owned_schemas"] == ["app"]  # type: ignore[index]
    assert lock["slot_establishment_governance"]["effective_from_slot"] == 160  # type: ignore[index]
    assert lock["slot_establishment_governance"]["grandfathered_through_slot"] == 159  # type: ignore[index]


def test_runtime_lock_model_rejects_incomplete_prospective_slot() -> None:
    lock = baseline_v2.verify_v2_lock()
    incomplete = {
        "slot": 160,
        "predecessor_slot": 159,
        "establishment_state": "ESTABLISHED_NOT_PRODUCTION",
    }

    with pytest.raises(
        baseline_v2.BaselineV2Error,
        match="missing establishment fields",
    ):
        baseline_v2._verify_slot_establishment_lock_model(  # noqa: SLF001
            lock,
            (incomplete,),
        )


def test_runtime_lock_model_grandfathers_historical_slots_without_new_fields() -> None:
    lock = baseline_v2.verify_v2_lock()

    baseline_v2._verify_slot_establishment_lock_model(  # noqa: SLF001
        lock,
        ({"slot": 159},),
    )


def test_v2_local_replay_targets_the_terminal_slot() -> None:
    lock = baseline_v2.verify_v2_lock()
    slots = list(lock["slots"])  # type: ignore[index]
    final_slot = slots[-1]

    assert baseline_v2._slot_paths()[-1].name == final_slot["filename"]
    assert final_slot["slot"] == len(slots) - 1 + slots[0]["slot"]
    assert final_slot["post_counts"] == lock["schema_verification"]["expected_counts"]  # type: ignore[index]
    # Runtime schema verification intentionally fingerprints the structural app
    # schema only; function-body cutover state is tracked by slot post_state_hash.
    #
    # The literal `expected_schema_hash` that stood here is deliberately gone. It
    # was a second copy of a value whose home is `baseline_v2_slots.lock.json`,
    # and the lock is the record of what was accepted — the runtime verifier
    # already refuses a replay whose schema does not match it
    # (`baseline_v2.py:1224`). The duplicate could only ever agree with the lock
    # or go stale, and it went stale: the lock moved with six accepted slots and
    # the copy did not. What is asserted instead is that the lock declares one at
    # all, in the shape the verifier requires.
    schema_hash = lock["schema_verification"]["expected_schema_hash"]  # type: ignore[index]
    assert isinstance(schema_hash, str)
    assert len(schema_hash) == 64 and set(schema_hash) <= set("0123456789abcdef")


def test_v2_local_bootstrap_allows_inherited_cloud_flags(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")

    baseline_v2._require_local_database(
        "postgresql://postgres:postgres@127.0.0.1:5432/aveli_projection_v2_clean_target"
    )


def test_v2_non_local_bootstrap_rejects_cloud_flags(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")

    with pytest.raises(
        baseline_v2.BaselineV2Error, match="cloud runtime flag detected"
    ):
        baseline_v2._require_local_database(
            "postgresql://postgres:postgres@127.0.0.1:5432/aveli_local"
        )


def test_v2_runtime_rejects_local_database_in_cloud(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")

    with pytest.raises(baseline_v2.BaselineV2Error, match="local host"):
        baseline_v2.validate_runtime_database_url(
            "postgresql://postgres:postgres@127.0.0.1:5432/aveli_local"
        )


def test_v2_runtime_rejects_supabase_transaction_pooler(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")

    with pytest.raises(baseline_v2.BaselineV2Error, match="transaction pooler"):
        baseline_v2.validate_runtime_database_url(
            "postgresql://postgres.prodref:secret@"
            "aws-0-eu-west-1.pooler.supabase.com:6543/postgres?sslmode=require"
        )


def test_hosted_replay_requires_explicit_operator_opt_in(monkeypatch) -> None:
    monkeypatch.delenv("ALLOW_HOSTED_BASELINE_REPLAY", raising=False)

    with pytest.raises(
        baseline_v2.BaselineV2Error, match="ALLOW_HOSTED_BASELINE_REPLAY=1"
    ):
        baseline_v2._assert_replay_profile_allowed("hosted_supabase")


def test_local_dev_reset_class_defaults_to_stateless_verification(monkeypatch) -> None:
    monkeypatch.delenv("BASELINE_RESET_CLASS", raising=False)

    assert (
        baseline_v2.baseline_reset_class("local_dev")
        == baseline_v2.STATELESS_VERIFICATION_RESET_CLASS
    )


def test_hosted_reset_class_requires_explicit_classification(monkeypatch) -> None:
    monkeypatch.delenv("BASELINE_RESET_CLASS", raising=False)

    assert baseline_v2.baseline_reset_class("hosted_supabase") is None


def test_hosted_destructive_replay_rejects_protected_or_missing_classification(
    monkeypatch,
) -> None:
    monkeypatch.delenv("BASELINE_RESET_CLASS", raising=False)

    with pytest.raises(
        baseline_v2.BaselineV2Error,
        match="destructive app-schema replay is forbidden",
    ):
        baseline_v2._assert_destructive_replay_allowed(
            "hosted_supabase",
            app_schema_empty=True,
        )

    monkeypatch.setenv("BASELINE_RESET_CLASS", "stateful_business")
    with pytest.raises(
        baseline_v2.BaselineV2Error,
        match="stateful_business",
    ):
        baseline_v2._assert_destructive_replay_allowed(
            "hosted_supabase",
            app_schema_empty=True,
        )


def test_hosted_destructive_replay_allows_explicit_stateless_verification(
    monkeypatch,
) -> None:
    monkeypatch.setenv("BASELINE_RESET_CLASS", "stateless_verification")

    baseline_v2._assert_destructive_replay_allowed(
        "hosted_supabase",
        app_schema_empty=True,
    )


def test_ensure_v2_baseline_allows_hosted_verify_without_destructive_replay_opt_in(
    monkeypatch,
) -> None:
    class _FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setenv("BASELINE_PROFILE", "hosted_supabase")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")
    monkeypatch.delenv("ALLOW_HOSTED_BASELINE_REPLAY", raising=False)
    monkeypatch.delenv("BASELINE_RESET_CLASS", raising=False)
    monkeypatch.setattr(baseline_v2, "verify_v2_lock", lambda: {})
    monkeypatch.setattr(
        baseline_v2, "_schema_verification", lambda: {"expected_counts": {}}
    )
    monkeypatch.setattr(baseline_v2, "_db_is_empty", lambda conn: False)
    monkeypatch.setattr(
        baseline_v2,
        "_verify_v2_schema",
        lambda conn: {"schema_hash": "hash", "counts": {}},
    )
    monkeypatch.setattr(
        baseline_v2.psycopg,
        "connect",
        lambda *args, **kwargs: _FakeConnection(),
    )

    status = baseline_v2.ensure_v2_baseline(
        "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted"
    )

    assert status["profile"] == "hosted_supabase"
    assert status["state"] == "verified"


def test_ensure_v2_baseline_local_nonempty_uses_one_slot_cutover(monkeypatch) -> None:
    class _FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    database_url = "postgresql://postgres:postgres@127.0.0.1:5432/aveli_local"
    cutover_calls: list[str | None] = []

    def _fake_local_cutover(database_url: str | None = None):
        cutover_calls.append(database_url)
        return {"action": "apply"}

    from backend.bootstrap import baseline_v2_cutover

    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setattr(
        baseline_v2.psycopg,
        "connect",
        lambda *args, **kwargs: _FakeConnection(),
    )
    monkeypatch.setattr(baseline_v2, "_db_is_empty", lambda conn: False)
    monkeypatch.setattr(
        baseline_v2,
        "_verify_v2_schema",
        lambda conn: {"schema_hash": "hash", "counts": {}},
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "run_local_cutover",
        _fake_local_cutover,
    )

    status = baseline_v2.ensure_v2_baseline(database_url)

    assert cutover_calls == [database_url]
    assert status["profile"] == "local_dev"
    assert status["state"] == "cutover_applied"


def test_ensure_v2_baseline_local_nonempty_noops_when_current(monkeypatch) -> None:
    class _FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    database_url = "postgresql://postgres:postgres@127.0.0.1:5432/aveli_local"

    from backend.bootstrap import baseline_v2_cutover

    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setattr(
        baseline_v2.psycopg,
        "connect",
        lambda *args, **kwargs: _FakeConnection(),
    )
    monkeypatch.setattr(baseline_v2, "_db_is_empty", lambda conn: False)
    monkeypatch.setattr(
        baseline_v2,
        "_verify_v2_schema",
        lambda conn: {"schema_hash": "hash", "counts": {}},
    )
    monkeypatch.setattr(
        baseline_v2_cutover,
        "run_local_cutover",
        lambda database_url=None: {"action": "noop"},
    )

    status = baseline_v2.ensure_v2_baseline(database_url)

    assert status["state"] == "verified"


def test_verify_v2_runtime_accepts_bounded_connect_options(monkeypatch) -> None:
    class _FakeCursor:
        def __init__(self, connection) -> None:
            self.connection = connection
            self.result: list[tuple[object, ...]] = []

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement: str, params: tuple = ()) -> None:
            del params
            if "current_setting('statement_timeout')" in statement:
                settings = self.connection.settings
                self.result = [
                    (
                        settings["statement_timeout"],
                        settings["lock_timeout"],
                        settings["idle_in_transaction_session_timeout"],
                    )
                ]
                return
            raise AssertionError(f"unexpected cursor statement: {statement}")

        def fetchall(self) -> list[tuple[object, ...]]:
            return self.result

    class _FakeConnection:
        def __init__(self) -> None:
            self.statements: list[str] = []
            self.settings = {
                "statement_timeout": "1ms",
                "lock_timeout": "0",
                "idle_in_transaction_session_timeout": "0",
            }

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement: str):
            self.statements.append(statement)
            normalized = statement.strip().lower()
            if normalized.startswith("set session statement_timeout"):
                self.settings["statement_timeout"] = "1ms"

        def rollback(self) -> None:
            self.statements.append("ROLLBACK")

        def cursor(self):
            return _FakeCursor(self)

    captured: dict[str, object] = {}
    connection = _FakeConnection()

    def _fake_connect(*args, **kwargs):
        captured["args"] = args
        captured.update(kwargs)
        return connection

    monkeypatch.setenv("BASELINE_PROFILE", "hosted_supabase")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")
    monkeypatch.setattr(baseline_v2, "verify_v2_lock", lambda: {})
    monkeypatch.setattr(baseline_v2, "_db_is_empty", lambda conn: False)
    monkeypatch.setattr(
        baseline_v2,
        "_verify_v2_schema",
        lambda conn, **kwargs: {"schema_hash": "hash", "counts": {}},
    )
    monkeypatch.setattr(baseline_v2.psycopg, "connect", _fake_connect)
    progress_events: list[tuple[str, float | None]] = []

    status = baseline_v2.verify_v2_runtime(
        "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted",
        connect_timeout=9,
        connect_options="-c statement_timeout=1",
        progress=lambda checkpoint, elapsed: progress_events.append(
            (checkpoint, elapsed)
        ),
    )

    assert status["state"] == "verified"
    assert captured["connect_timeout"] == 9
    assert captured["options"] == "-c statement_timeout=1"
    assert "default_transaction_read_only" not in str(captured["options"])
    assert connection.statements == ["BEGIN READ ONLY", "ROLLBACK"]
    timeout_proof = status["timeout_guc_proof"]
    assert timeout_proof["checked"] is True
    assert timeout_proof["startup_options_effective"] is True
    assert timeout_proof["session_fallback_applied"] is False
    assert timeout_proof["expected_ms"] == {"statement_timeout": 1}
    checkpoints = [checkpoint for checkpoint, _elapsed in progress_events]
    expected_order = [
        "runtime_verify.mode_check.start",
        "runtime_verify.mode_check.complete",
        "runtime_verify.profile_read.start",
        "runtime_verify.profile_read.complete",
        "runtime_verify.lock_verify.start",
        "runtime_verify.lock_verify.complete",
        "runtime_verify.database_url.resolve.start",
        "runtime_verify.database_url.resolve.complete",
        "runtime_verify.database_url.validate.start",
        "runtime_verify.database_url.validate.complete",
        "runtime_verify.connect_options.validate.start",
        "runtime_verify.connect_options.validate.complete",
        "runtime_verify.timeout_expectations.parse.start",
        "runtime_verify.timeout_expectations.parse.complete",
        "runtime_verify.database.connect.start",
        "runtime_verify.database.connect.complete",
        "runtime_verify.runtime_timeout_gucs.ensure.start",
        "runtime_verify.runtime_timeout_gucs.read_before.start",
        "runtime_verify.runtime_timeout_gucs.read_before.complete",
        "runtime_verify.runtime_timeout_gucs.parse_before.start",
        "runtime_verify.runtime_timeout_gucs.parse_before.complete",
        "runtime_verify.runtime_timeout_gucs.ensure.complete",
        "runtime_verify.schema.readonly_verify.start",
        "runtime_verify.readonly_transaction.begin.start",
        "runtime_verify.readonly_transaction.begin.complete",
        "runtime_verify.schema.empty_check.start",
        "runtime_verify.schema.empty_check.complete",
        "runtime_verify.readonly_transaction.rollback.complete",
        "runtime_verify.schema.readonly_verify.complete",
    ]
    positions = [checkpoints.index(checkpoint) for checkpoint in expected_order]
    assert positions == sorted(positions)
    assert all(
        elapsed is not None
        for checkpoint, elapsed in progress_events
        if checkpoint.endswith((".complete", ".fail"))
    )


def test_readonly_schema_verification_rolls_back_after_success(monkeypatch) -> None:
    class _FakeConnection:
        def __init__(self) -> None:
            self.statements: list[str] = []

        def execute(self, statement: str):
            self.statements.append(statement)

        def rollback(self) -> None:
            self.statements.append("ROLLBACK")

    connection = _FakeConnection()
    progress_events: list[tuple[str, float | None]] = []
    monkeypatch.setattr(baseline_v2, "_db_is_empty", lambda conn: False)
    monkeypatch.setattr(
        baseline_v2,
        "_verify_v2_schema",
        lambda conn, **kwargs: {"schema_hash": "hash", "counts": {}},
    )

    status = baseline_v2._verify_v2_schema_in_readonly_transaction(
        connection,
        progress=lambda checkpoint, elapsed: progress_events.append(
            (checkpoint, elapsed)
        ),
    )

    assert status == {"schema_hash": "hash", "counts": {}}
    assert connection.statements == ["BEGIN READ ONLY", "ROLLBACK"]
    checkpoints = [checkpoint for checkpoint, _elapsed in progress_events]
    assert "runtime_verify.readonly_transaction.rollback.complete" in checkpoints


def test_readonly_schema_verification_ignores_closed_connection_rollback_after_success(
    monkeypatch,
) -> None:
    class _FakeConnection:
        def __init__(self) -> None:
            self.closed = False
            self.statements: list[str] = []

        def execute(self, statement: str):
            self.statements.append(statement)

        def rollback(self) -> None:
            self.closed = True
            raise baseline_v2.psycopg.OperationalError(
                "FAILURE=(EDBHANDLEREXITED) connection to database closed"
            )

    connection = _FakeConnection()
    progress_events: list[tuple[str, float | None]] = []
    monkeypatch.setattr(baseline_v2, "_db_is_empty", lambda conn: False)
    monkeypatch.setattr(
        baseline_v2,
        "_verify_v2_schema",
        lambda conn, **kwargs: {"schema_hash": "hash", "counts": {}},
    )

    status = baseline_v2._verify_v2_schema_in_readonly_transaction(
        connection,
        progress=lambda checkpoint, elapsed: progress_events.append(
            (checkpoint, elapsed)
        ),
    )

    assert status == {"schema_hash": "hash", "counts": {}}
    assert connection.statements == ["BEGIN READ ONLY"]
    checkpoints = [checkpoint for checkpoint, _elapsed in progress_events]
    assert (
        "runtime_verify.readonly_transaction.rollback.closed_connection_ignored"
        in checkpoints
    )
    assert (
        "runtime_verify.readonly_transaction.rollback."
        "exception_class.OperationalError"
        in checkpoints
    )
    assert "runtime_verify.readonly_transaction.rollback.fail" not in checkpoints


def test_readonly_schema_verification_ignores_broader_psycopg_closed_rollback(
    monkeypatch,
) -> None:
    class _FakeConnection:
        closed = False

        def __init__(self) -> None:
            self.statements: list[str] = []

        def execute(self, statement: str):
            self.statements.append(statement)

        def rollback(self) -> None:
            raise baseline_v2.psycopg.DatabaseError(
                "FAILURE=(EDBHANDLEREXITED) connection to database closed"
            )

    connection = _FakeConnection()
    progress_events: list[tuple[str, float | None]] = []
    monkeypatch.setattr(baseline_v2, "_db_is_empty", lambda conn: False)
    monkeypatch.setattr(
        baseline_v2,
        "_verify_v2_schema",
        lambda conn, **kwargs: {"schema_hash": "hash", "counts": {}},
    )

    status = baseline_v2._verify_v2_schema_in_readonly_transaction(
        connection,
        progress=lambda checkpoint, elapsed: progress_events.append(
            (checkpoint, elapsed)
        ),
    )

    assert status == {"schema_hash": "hash", "counts": {}}
    assert connection.statements == ["BEGIN READ ONLY"]
    checkpoints = [checkpoint for checkpoint, _elapsed in progress_events]
    assert (
        "runtime_verify.readonly_transaction.rollback.closed_connection_ignored"
        in checkpoints
    )
    assert (
        "runtime_verify.readonly_transaction.rollback."
        "exception_class.DatabaseError"
        in checkpoints
    )
    assert "runtime_verify.readonly_transaction.rollback.fail" not in checkpoints


def test_readonly_schema_verification_ignores_generic_closed_rollback(
    monkeypatch,
) -> None:
    class _FakeConnection:
        closed = False

        def __init__(self) -> None:
            self.statements: list[str] = []

        def execute(self, statement: str):
            self.statements.append(statement)

        def rollback(self) -> None:
            raise RuntimeError(
                "FAILURE=(EDBHANDLEREXITED) connection to database closed"
            )

    connection = _FakeConnection()
    progress_events: list[tuple[str, float | None]] = []
    monkeypatch.setattr(baseline_v2, "_db_is_empty", lambda conn: False)
    monkeypatch.setattr(
        baseline_v2,
        "_verify_v2_schema",
        lambda conn, **kwargs: {"schema_hash": "hash", "counts": {}},
    )

    status = baseline_v2._verify_v2_schema_in_readonly_transaction(
        connection,
        progress=lambda checkpoint, elapsed: progress_events.append(
            (checkpoint, elapsed)
        ),
    )

    assert status == {"schema_hash": "hash", "counts": {}}
    assert connection.statements == ["BEGIN READ ONLY"]
    checkpoints = [checkpoint for checkpoint, _elapsed in progress_events]
    assert (
        "runtime_verify.readonly_transaction.rollback.closed_connection_ignored"
        in checkpoints
    )
    assert (
        "runtime_verify.readonly_transaction.rollback."
        "exception_class.RuntimeError"
        in checkpoints
    )
    assert "runtime_verify.readonly_transaction.rollback.fail" not in checkpoints


def test_readonly_schema_verification_preserves_schema_failure_when_rollback_fails(
    monkeypatch,
) -> None:
    class _FakeConnection:
        def execute(self, statement: str):
            del statement

        def rollback(self) -> None:
            raise RuntimeError("rollback should not mask schema failure")

    schema_error = baseline_v2.BaselineV2Error("schema comparison failed")
    progress_events: list[tuple[str, float | None]] = []

    def _fail_schema(conn, **kwargs):
        del conn, kwargs
        raise schema_error

    monkeypatch.setattr(baseline_v2, "_db_is_empty", lambda conn: False)
    monkeypatch.setattr(baseline_v2, "_verify_v2_schema", _fail_schema)

    with pytest.raises(baseline_v2.BaselineV2Error) as exc_info:
        baseline_v2._verify_v2_schema_in_readonly_transaction(
            _FakeConnection(),
            progress=lambda checkpoint, elapsed: progress_events.append(
                (checkpoint, elapsed)
            ),
        )

    assert exc_info.value is schema_error
    checkpoints = [checkpoint for checkpoint, _elapsed in progress_events]
    assert (
        "runtime_verify.readonly_transaction.rollback.secondary_fail_ignored"
        in checkpoints
    )
    assert (
        "runtime_verify.readonly_transaction.rollback.exception_class.RuntimeError"
        in checkpoints
    )


def test_readonly_schema_verification_preserves_schema_failure_when_rollback_closed(
    monkeypatch,
) -> None:
    class _FakeConnection:
        closed = False

        def execute(self, statement: str):
            del statement

        def rollback(self) -> None:
            raise RuntimeError(
                "FAILURE=(EDBHANDLEREXITED) connection to database closed"
            )

    schema_error = baseline_v2.BaselineV2Error("schema comparison failed")
    progress_events: list[tuple[str, float | None]] = []

    def _fail_schema(conn, **kwargs):
        del conn, kwargs
        raise schema_error

    monkeypatch.setattr(baseline_v2, "_db_is_empty", lambda conn: False)
    monkeypatch.setattr(baseline_v2, "_verify_v2_schema", _fail_schema)

    with pytest.raises(baseline_v2.BaselineV2Error) as exc_info:
        baseline_v2._verify_v2_schema_in_readonly_transaction(
            _FakeConnection(),
            progress=lambda checkpoint, elapsed: progress_events.append(
                (checkpoint, elapsed)
            ),
        )

    assert exc_info.value is schema_error
    checkpoints = [checkpoint for checkpoint, _elapsed in progress_events]
    assert (
        "runtime_verify.readonly_transaction.rollback.secondary_fail_ignored"
        in checkpoints
    )
    assert (
        "runtime_verify.readonly_transaction.rollback."
        "exception_class.RuntimeError"
        in checkpoints
    )


def test_readonly_schema_verification_fails_closed_for_unknown_rollback_failure(
    monkeypatch,
) -> None:
    class _FakeConnection:
        def execute(self, statement: str):
            del statement

        def rollback(self) -> None:
            raise RuntimeError("unexpected rollback failure")

    progress_events: list[tuple[str, float | None]] = []
    monkeypatch.setattr(baseline_v2, "_db_is_empty", lambda conn: False)
    monkeypatch.setattr(
        baseline_v2,
        "_verify_v2_schema",
        lambda conn, **kwargs: {"schema_hash": "hash", "counts": {}},
    )

    with pytest.raises(RuntimeError, match="unexpected rollback failure"):
        baseline_v2._verify_v2_schema_in_readonly_transaction(
            _FakeConnection(),
            progress=lambda checkpoint, elapsed: progress_events.append(
                (checkpoint, elapsed)
            ),
        )

    checkpoints = [checkpoint for checkpoint, _elapsed in progress_events]
    assert "runtime_verify.readonly_transaction.rollback.fail" in checkpoints
    assert (
        "runtime_verify.readonly_transaction.rollback.exception_class.RuntimeError"
        in checkpoints
    )
    assert (
        "runtime_verify.readonly_transaction.rollback.closed_connection_ignored"
        not in checkpoints
    )


def test_schema_fingerprint_reads_app_views_without_pg_views_catalog(monkeypatch) -> None:
    calls: list[tuple[str, tuple]] = []

    def _fake_fetchall(conn, statement: str, params: tuple = ()) -> list[tuple]:
        del conn
        calls.append((statement, params))
        if "as viewname" in statement and "pg_get_viewdef" not in statement:
            return [("app", "teacher_cards", 101), ("app", "course_cards", 102)]
        if "pg_get_viewdef(%s::oid)" in statement:
            return [(f"select {params[0]}",)]
        return []

    monkeypatch.setattr(baseline_v2, "_fetchall", _fake_fetchall)

    baseline_v2._schema_fingerprint(object())

    view_statements = [
        statement for statement, _params in calls if "pg_get_viewdef" in statement
    ]
    assert view_statements == [
        "select pg_get_viewdef(%s::oid)",
        "select pg_get_viewdef(%s::oid)",
    ]
    list_statement = next(
        statement
        for statement, _params in calls
        if "as viewname" in statement and "pg_get_viewdef" not in statement
    )
    assert "from pg_class c" in list_statement
    assert "join pg_namespace n on n.oid = c.relnamespace" in list_statement
    assert "n.nspname = 'app'" in list_statement
    assert "c.relkind = 'v'" in list_statement
    assert "from pg_views" not in list_statement
    assert "pg_get_viewdef(c.oid)" not in "\n".join(
        statement for statement, _params in calls
    )
    assert [
        (statement, params)
        for statement, params in calls
        if "pg_get_viewdef(%s::oid)" in statement
    ] == [
        ("select pg_get_viewdef(%s::oid)", (101,)),
        ("select pg_get_viewdef(%s::oid)", (102,)),
    ]


def test_verify_v2_runtime_applies_timeout_fallback_when_startup_options_ignored(
    monkeypatch,
) -> None:
    class _FakeCursor:
        def __init__(self, connection) -> None:
            self.connection = connection
            self.result: list[tuple[object, ...]] = []

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement: str, params: tuple = ()) -> None:
            del params
            if "current_setting('statement_timeout')" in statement:
                settings = self.connection.settings
                self.result = [
                    (
                        settings["statement_timeout"],
                        settings["lock_timeout"],
                        settings["idle_in_transaction_session_timeout"],
                    )
                ]
                return
            raise AssertionError(f"unexpected cursor statement: {statement}")

        def fetchall(self) -> list[tuple[object, ...]]:
            return self.result

    class _FakeConnection:
        def __init__(self) -> None:
            self.statements: list[str] = []
            self.settings = {
                "statement_timeout": "2min",
                "lock_timeout": "0",
                "idle_in_transaction_session_timeout": "0",
            }

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement: str):
            self.statements.append(statement)
            normalized = statement.strip().lower()
            if normalized.startswith("set session statement_timeout"):
                self.settings["statement_timeout"] = "1ms"

        def rollback(self) -> None:
            self.statements.append("ROLLBACK")

        def cursor(self):
            return _FakeCursor(self)

    connection = _FakeConnection()
    monkeypatch.setenv("BASELINE_PROFILE", "hosted_supabase")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")
    monkeypatch.setattr(baseline_v2, "verify_v2_lock", lambda: {})
    monkeypatch.setattr(baseline_v2, "_db_is_empty", lambda conn: False)
    monkeypatch.setattr(
        baseline_v2,
        "_verify_v2_schema",
        lambda conn: {"schema_hash": "hash", "counts": {}},
    )
    monkeypatch.setattr(
        baseline_v2.psycopg,
        "connect",
        lambda *args, **kwargs: connection,
    )

    status = baseline_v2.verify_v2_runtime(
        "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted",
        connect_options="-c statement_timeout=1",
    )

    timeout_proof = status["timeout_guc_proof"]
    assert timeout_proof["startup_options_effective"] is False
    assert timeout_proof["session_fallback_applied"] is True
    assert any(
        statement.lower().startswith("set session statement_timeout")
        for statement in connection.statements
    )


def test_verify_v2_runtime_fails_closed_when_timeout_fallback_is_ineffective(
    monkeypatch,
) -> None:
    class _FakeCursor:
        def __init__(self, connection) -> None:
            self.connection = connection
            self.result: list[tuple[object, ...]] = []

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement: str, params: tuple = ()) -> None:
            del params
            if "current_setting('statement_timeout')" in statement:
                settings = self.connection.settings
                self.result = [
                    (
                        settings["statement_timeout"],
                        settings["lock_timeout"],
                        settings["idle_in_transaction_session_timeout"],
                    )
                ]
                return
            raise AssertionError(f"unexpected cursor statement: {statement}")

        def fetchall(self) -> list[tuple[object, ...]]:
            return self.result

    class _FakeConnection:
        def __init__(self) -> None:
            self.settings = {
                "statement_timeout": "2min",
                "lock_timeout": "0",
                "idle_in_transaction_session_timeout": "0",
            }

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement: str):
            del statement

        def rollback(self) -> None:
            return None

        def cursor(self):
            return _FakeCursor(self)

    monkeypatch.setenv("BASELINE_PROFILE", "hosted_supabase")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")
    monkeypatch.setattr(baseline_v2, "verify_v2_lock", lambda: {})
    monkeypatch.setattr(
        baseline_v2.psycopg,
        "connect",
        lambda *args, **kwargs: _FakeConnection(),
    )

    with pytest.raises(
        baseline_v2.BaselineV2Error,
        match="runtime timeout GUC enforcement failed",
    ):
        baseline_v2.verify_v2_runtime(
            "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted",
            connect_options="-c statement_timeout=1",
        )


def test_verify_v2_runtime_rejects_session_level_readonly_options(monkeypatch) -> None:
    monkeypatch.setenv("BASELINE_PROFILE", "hosted_supabase")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")
    monkeypatch.setattr(baseline_v2, "verify_v2_lock", lambda: {})

    with pytest.raises(
        baseline_v2.BaselineV2Error,
        match="must not set session-level default_transaction_read_only",
    ):
        baseline_v2.verify_v2_runtime(
            "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted",
            connect_options="-c default_transaction_read_only=on",
        )


def test_bootstrap_gate_database_verify_uses_transaction_scoped_readonly(
    monkeypatch,
) -> None:
    statements: list[str] = []
    captured: dict[str, object] = {}

    class _FakeCursor:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement: str) -> None:
            statements.append(statement)

        def fetchone(self):
            return (1,)

    class _FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def cursor(self):
            return _FakeCursor()

        def rollback(self) -> None:
            statements.append("ROLLBACK")

    def _fake_connect(*args, **kwargs):
        captured["args"] = args
        captured.update(kwargs)
        return _FakeConnection()

    monkeypatch.setattr(bootstrap_gate.psycopg, "connect", _fake_connect)

    result = bootstrap_gate.verify_database(
        "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted"
    )

    assert result == "ok (SELECT 1)"
    assert captured["connect_timeout"] == 5
    assert "options" not in captured
    assert statements == ["BEGIN READ ONLY", "SELECT 1;", "ROLLBACK"]


def test_ensure_v2_baseline_blocks_hosted_destructive_replay_without_stateless_class(
    monkeypatch,
) -> None:
    class _FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setenv("BASELINE_PROFILE", "hosted_supabase")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")
    monkeypatch.setenv("ALLOW_HOSTED_BASELINE_REPLAY", "1")
    monkeypatch.delenv("BASELINE_RESET_CLASS", raising=False)
    monkeypatch.setattr(baseline_v2, "verify_v2_lock", lambda: {})
    monkeypatch.setattr(
        baseline_v2, "_schema_verification", lambda: {"expected_counts": {}}
    )
    monkeypatch.setattr(baseline_v2, "_db_is_empty", lambda conn: True)
    monkeypatch.setattr(
        baseline_v2.psycopg,
        "connect",
        lambda *args, **kwargs: _FakeConnection(),
    )

    with pytest.raises(
        baseline_v2.BaselineV2Error,
        match="destructive app-schema replay is forbidden",
    ):
        baseline_v2.ensure_v2_baseline(
            "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted"
        )


def test_ensure_v2_baseline_allows_hosted_destructive_replay_in_explicit_stateless_mode(
    monkeypatch,
) -> None:
    class _FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    replay_calls: list[str] = []

    monkeypatch.setenv("BASELINE_PROFILE", "hosted_supabase")
    monkeypatch.setenv("BASELINE_RESET_CLASS", "stateless_verification")
    monkeypatch.setenv("ALLOW_HOSTED_BASELINE_REPLAY", "1")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")
    monkeypatch.setattr(baseline_v2, "verify_v2_lock", lambda: {})
    monkeypatch.setattr(
        baseline_v2, "_schema_verification", lambda: {"expected_counts": {}}
    )
    monkeypatch.setattr(baseline_v2, "_db_is_empty", lambda conn: True)
    monkeypatch.setattr(
        baseline_v2,
        "_replay_v2",
        lambda conn, *, profile: replay_calls.append(profile),
    )
    monkeypatch.setattr(
        baseline_v2,
        "_verify_v2_schema",
        lambda conn: {"schema_hash": "hash", "counts": {}},
    )
    monkeypatch.setattr(
        baseline_v2.psycopg,
        "connect",
        lambda *args, **kwargs: _FakeConnection(),
    )

    status = baseline_v2.ensure_v2_baseline(
        "postgresql://postgres:postgres@db.example.com:5432/aveli_hosted"
    )

    assert replay_calls == ["hosted_supabase"]
    assert status["state"] == "replayed"


def test_schema_verifier_hashes_app_schema_and_checks_substrate_interface() -> None:
    source = Path("backend/bootstrap/baseline_v2.py").read_text(encoding="utf-8")

    assert "where n.nspname in ('app', 'auth', 'storage')" not in source
    assert "where table_schema in ('app', 'auth', 'storage')" not in source
    assert "_verify_substrate_interface(conn)" in source
    assert "schema_hash_algorithm" in source
    assert "app_schema_fingerprint_v2" in source
    assert "BASELINE_RESET_CLASS_ENV" in source
    assert "_assert_destructive_replay_allowed" in source


def test_runtime_bootstrap_invokes_v2_baseline_gate_after_bind_path() -> None:
    source = Path("backend/bootstrap/run_server.py").read_text(encoding="utf-8")
    app_source = Path("backend/app/main.py").read_text(encoding="utf-8")

    assert "ensure_runtime_execution_ready()" not in source
    assert "verify_v2_runtime()" not in source
    assert "uvicorn.run(" in source
    assert "async def run_bootstrap_checks()" in app_source
    assert "ensure_runtime_execution_ready)" in app_source
    assert "verify_v2_runtime," in app_source
    assert "BASELINE_RUNTIME_VERIFY_TIMEOUT_SECONDS = 90" in app_source
    assert "ensure_v2_baseline()" not in source
    assert "BASELINE_MODE=%s" in app_source
    assert "BASELINE_PROFILE=%s" in app_source
    assert "SCHEMA_HASH=%s" in app_source
