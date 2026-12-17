"""Assertions for disposable slot-proof databases. No journal rows leave this module."""
import re

_CONTROLLER_DATABASES = {
    "b02_controller", "media_controller", "errata_controller", "slot192_controller",
    "errata193_controller", "errata199_controller", "slot200_controller", "slot201_controller",
    "slot202_controller", "slot203_controller", "slot204_controller", "slot205_controller", "slot206_controller", "slot207_controller", "slot209_controller", "slot210_controller", "slot211_controller", "slot212_controller", "slot213_controller", "slot214_controller", "slot215_controller", "slot216_controller",
}


def _require_local_proof_database(conn):
    info = conn.info
    if info.host != "127.0.0.1" or info.hostaddr != "127.0.0.1":
        raise ValueError("disposable loopback slot-proof database required")
    if not (
        info.dbname in _CONTROLLER_DATABASES
        or re.fullmatch(r"aveli_epv3_[a-f0-9]{16}", info.dbname)
    ):
        raise ValueError("disposable loopback slot-proof database required")


def assert_candidate_rollback_left_no_journal_entry(conn):
    _require_local_proof_database(conn)
    assert conn.execute(
        "select not exists (select 1 from app.baseline_v2_cutover_runs)"
    ).fetchone() == (True,), "rolled-back cutover persisted a journal entry"


def assert_slot_185_apply_and_noop_were_recorded(conn):
    _require_local_proof_database(conn)
    rows = conn.execute(
        "select promotion_action, current_slot, target_slot "
        "from app.baseline_v2_cutover_runs order by recorded_at, id"
    ).fetchall()
    assert rows == [("apply", 184, 185), ("noop", 185, 185)]
