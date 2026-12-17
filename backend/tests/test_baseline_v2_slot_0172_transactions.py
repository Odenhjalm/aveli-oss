"""Real release path, including rollback after DDL, for supplement slot 0172."""

import json
import psycopg
import pytest

from backend.bootstrap import baseline_v2, baseline_v2_cutover as cutover
from tests.test_baseline_v2_cutover_narration import _replayed_database, _slot_entries


def test_slot_0172_release_and_repeat_preserve_predecessor_data():
    entries = [e for e in _slot_entries() if e["slot"] <= 172]
    with _replayed_database(upto=171) as info:
        result = cutover._run_db_cutover_phase(info, entries)
        assert [e["slot"] for e in result["applied_slots"]] == [172]
        with psycopg.connect(info) as conn:
            assert cutover._state_fingerprint(conn) == entries[-1]["post_state_hash"]
            assert baseline_v2._schema_fingerprint(conn) == next(
                e["runtime_schema_hash"]
                for e in json.loads(baseline_v2.BASELINE_V2_LOCK_FILE.read_text())[
                    "slots"
                ]
                if e["slot"] == 172
            )
            assert (
                conn.execute(
                    "select count(*) from app.teacher_offer_campaign_supplements"
                ).fetchone()[0]
                == 0
            )
            assert (
                conn.execute(
                    "select target_slot from app.baseline_v2_cutover_runs order by recorded_at desc limit 1"
                ).fetchone()[0]
                == 172
            )
        assert cutover._run_db_cutover_phase(info, entries)["plan"]["action"] == "noop"


def test_slot_0172_journal_failure_rolls_back_all_ddl(monkeypatch):
    entries = [e for e in _slot_entries() if e["slot"] <= 172]

    def fail(*args, **kwargs):
        raise RuntimeError("injected journal failure")

    with _replayed_database(upto=171) as info:
        monkeypatch.setattr(cutover, "_write_cutover_narration", fail)
        with pytest.raises(RuntimeError, match="injected journal failure"):
            cutover._run_db_cutover_phase(info, entries)
        with psycopg.connect(info) as conn:
            assert cutover._state_fingerprint(conn) == entries[-2]["post_state_hash"]
            assert (
                conn.execute(
                    "select to_regclass('app.teacher_offer_campaign_supplements')"
                ).fetchone()[0]
                is None
            )
