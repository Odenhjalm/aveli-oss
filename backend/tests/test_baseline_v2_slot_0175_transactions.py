"""Real release path, rollback after DDL, and the runtime schema verification for the credential substrate slot 0175."""

import json
import psycopg
import pytest

from backend.bootstrap import baseline_v2, baseline_v2_cutover as cutover
from tests.test_baseline_v2_cutover_narration import _replayed_database, _slot_entries

RELATIONS = (
    "app.credential_definitions",
    "app.credentials",
    "app.credential_events",
    "app.credential_visibility",
    "app.credential_visibility_consents",
)


def _lock_runtime_hash(slot: int) -> str:
    return next(
        e["runtime_schema_hash"]
        for e in json.loads(baseline_v2.BASELINE_V2_LOCK_FILE.read_text())["slots"]
        if e["slot"] == slot
    )


def test_slot_0175_release_and_repeat_preserve_predecessor_data():
    entries = [e for e in _slot_entries() if e["slot"] <= 175]
    with _replayed_database(upto=174) as info:
        result = cutover._run_db_cutover_phase(info, entries)
        assert [e["slot"] for e in result["applied_slots"]] == [175]
        with psycopg.connect(info) as conn:
            assert cutover._state_fingerprint(conn) == entries[-1]["post_state_hash"]
            assert baseline_v2._schema_fingerprint(conn) == _lock_runtime_hash(175)
            for relation in RELATIONS:
                assert conn.execute(f"select count(*) from {relation}").fetchone()[0] == 0
            assert conn.execute("select last_value, is_called from app.credential_number_seq").fetchone() == (1, False)
            assert (
                conn.execute(
                    "select target_slot from app.baseline_v2_cutover_runs order by recorded_at desc limit 1"
                ).fetchone()[0]
                == 175
            )
        assert cutover._run_db_cutover_phase(info, entries)["plan"]["action"] == "noop"


def test_slot_0175_journal_failure_rolls_back_all_ddl(monkeypatch):
    entries = [e for e in _slot_entries() if e["slot"] <= 175]

    def fail(*args, **kwargs):
        raise RuntimeError("injected journal failure")

    with _replayed_database(upto=174) as info:
        monkeypatch.setattr(cutover, "_write_cutover_narration", fail)
        with pytest.raises(RuntimeError, match="injected journal failure"):
            cutover._run_db_cutover_phase(info, entries)
        with psycopg.connect(info) as conn:
            assert cutover._state_fingerprint(conn) == entries[-2]["post_state_hash"]
            assert conn.execute("select to_regclass('app.credentials')").fetchone()[0] is None
            assert conn.execute("select to_regtype('app.credential_status')").fetchone()[0] is None


def test_runtime_schema_verification_accepts_0175():
    entries = [e for e in _slot_entries() if e["slot"] <= 175]
    lock = json.loads(baseline_v2.BASELINE_V2_LOCK_FILE.read_text())
    with _replayed_database(upto=174) as info:
        cutover._run_db_cutover_phase(info, entries)
        with psycopg.connect(info) as conn:
            if lock["protected_max_slot"] == 175:
                verification = baseline_v2._verify_v2_schema_in_readonly_transaction(conn)
                assert verification["schema_hash"] == _lock_runtime_hash(175)
            else:
                with pytest.raises(baseline_v2.BaselineV2Error) as excinfo:
                    baseline_v2._verify_v2_schema_in_readonly_transaction(conn)
                assert "legacy columns present" not in str(excinfo.value)
                assert "schema hash mismatch" in str(excinfo.value)
            assert conn.execute(
                "select count(*) from information_schema.columns where table_schema = 'app' "
                "and column_name in ('created_by', 'is_published', 'course_step', 'is_admin', 'role_v2')"
            ).fetchone()[0] == 0
