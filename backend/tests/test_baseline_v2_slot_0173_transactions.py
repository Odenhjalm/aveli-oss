"""Real release path, including rollback after DDL, for the assessment substrate slot 0173."""

import json
import psycopg
import pytest

from backend.bootstrap import baseline_v2, baseline_v2_cutover as cutover
from tests.test_baseline_v2_cutover_narration import _replayed_database, _slot_entries


def test_slot_0173_release_and_repeat_preserve_predecessor_data():
    entries = [e for e in _slot_entries() if e["slot"] <= 173]
    with _replayed_database(upto=172) as info:
        result = cutover._run_db_cutover_phase(info, entries)
        assert [e["slot"] for e in result["applied_slots"]] == [173]
        with psycopg.connect(info) as conn:
            assert cutover._state_fingerprint(conn) == entries[-1]["post_state_hash"]
            assert baseline_v2._schema_fingerprint(conn) == next(
                e["runtime_schema_hash"]
                for e in json.loads(baseline_v2.BASELINE_V2_LOCK_FILE.read_text())[
                    "slots"
                ]
                if e["slot"] == 173
            )
            # The substrate is created empty: the slot writes no row.
            for relation in (
                "app.assessments",
                "app.assessment_versions",
                "app.assessment_version_retirements",
                "app.assessment_questions",
                "app.assessment_answer_keys",
                "app.assessment_attempts",
                "app.assessment_generation_runs",
                "app.aveli_conduct_questions",
                "app.aveli_conduct_answer_keys",
            ):
                assert conn.execute(f"select count(*) from {relation}").fetchone()[0] == 0
            assert (
                conn.execute(
                    "select target_slot from app.baseline_v2_cutover_runs order by recorded_at desc limit 1"
                ).fetchone()[0]
                == 173
            )
        assert cutover._run_db_cutover_phase(info, entries)["plan"]["action"] == "noop"


def test_slot_0173_journal_failure_rolls_back_all_ddl(monkeypatch):
    entries = [e for e in _slot_entries() if e["slot"] <= 173]

    def fail(*args, **kwargs):
        raise RuntimeError("injected journal failure")

    with _replayed_database(upto=172) as info:
        monkeypatch.setattr(cutover, "_write_cutover_narration", fail)
        with pytest.raises(RuntimeError, match="injected journal failure"):
            cutover._run_db_cutover_phase(info, entries)
        with psycopg.connect(info) as conn:
            assert cutover._state_fingerprint(conn) == entries[-2]["post_state_hash"]
            assert conn.execute("select to_regclass('app.assessments')").fetchone()[0] is None
            assert (
                conn.execute("select to_regtype('app.assessment_scope')").fetchone()[0]
                is None
            )
