
import json
import psycopg
import pytest

from backend.bootstrap import baseline_v2, baseline_v2_cutover as cutover
from tests.test_baseline_v2_cutover_narration import _replayed_database, _slot_entries


def _assessments_columns(conn) -> list[str]:
    return [
        row[0]
        for row in conn.execute(
            "select column_name from information_schema.columns "
            "where table_schema = 'app' and table_name = 'assessments' order by column_name"
        ).fetchall()
    ]


def test_slot_0174_release_renames_the_author_column_and_repeats_as_noop():
    entries = [e for e in _slot_entries() if e["slot"] <= 174]
    with _replayed_database(upto=173) as info:
        with psycopg.connect(info) as conn:
            assert "created_by" in _assessments_columns(conn)
        result = cutover._run_db_cutover_phase(info, entries)
        assert [e["slot"] for e in result["applied_slots"]] == [174]
        with psycopg.connect(info) as conn:
            assert cutover._state_fingerprint(conn) == entries[-1]["post_state_hash"]
            assert baseline_v2._schema_fingerprint(conn) == next(
                e["runtime_schema_hash"]
                for e in json.loads(baseline_v2.BASELINE_V2_LOCK_FILE.read_text())["slots"]
                if e["slot"] == 174
            )
            columns = _assessments_columns(conn)
            assert "author_user_id" in columns and "created_by" not in columns
            assert conn.execute(
                "select count(*) from pg_constraint where conname = 'assessments_author_user_id_fkey'"
            ).fetchone()[0] == 1
            assert conn.execute("select count(*) from app.assessments").fetchone()[0] == 0
            assert (
                conn.execute(
                    "select target_slot from app.baseline_v2_cutover_runs order by recorded_at desc limit 1"
                ).fetchone()[0]
                == 174
            )
        assert cutover._run_db_cutover_phase(info, entries)["plan"]["action"] == "noop"


def test_slot_0174_journal_failure_rolls_back_the_rename(monkeypatch):
    entries = [e for e in _slot_entries() if e["slot"] <= 174]

    def fail(*args, **kwargs):
        raise RuntimeError("injected journal failure")

    with _replayed_database(upto=173) as info:
        monkeypatch.setattr(cutover, "_write_cutover_narration", fail)
        with pytest.raises(RuntimeError, match="injected journal failure"):
            cutover._run_db_cutover_phase(info, entries)
        with psycopg.connect(info) as conn:
            assert cutover._state_fingerprint(conn) == entries[-2]["post_state_hash"]
            columns = _assessments_columns(conn)
            assert "created_by" in columns and "author_user_id" not in columns


def test_runtime_schema_verification_refuses_0173_and_accepts_0174():
    entries = [e for e in _slot_entries() if e["slot"] <= 174]
    lock = json.loads(baseline_v2.BASELINE_V2_LOCK_FILE.read_text())
    with _replayed_database(upto=173) as info:
        with psycopg.connect(info) as conn:
            with pytest.raises(baseline_v2.BaselineV2Error, match="legacy columns present"):
                baseline_v2._verify_v2_schema_in_readonly_transaction(conn)
        cutover._run_db_cutover_phase(info, entries)
        with psycopg.connect(info) as conn:
            if lock["protected_max_slot"] == 174:
                verification = baseline_v2._verify_v2_schema_in_readonly_transaction(conn)
                assert verification["schema_hash"] == next(
                    e["runtime_schema_hash"] for e in lock["slots"] if e["slot"] == 174
                )
            else:
                with pytest.raises(baseline_v2.BaselineV2Error) as excinfo:
                    baseline_v2._verify_v2_schema_in_readonly_transaction(conn)
                message = str(excinfo.value)
                assert "legacy columns present" not in message
                assert "schema hash mismatch" in message
