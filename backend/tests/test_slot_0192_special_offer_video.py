"""Validate evidence from an independent slot 0192 database replay.

The integration environment runs the cases in _slot_0192.py in an isolated
cluster, records its process result and binds the report to the SQL bytes.
Absent evidence must fail this integration test. The offline source checks
do not assert that a replay took place.
"""

import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_slot_0192_real_database_replay_cases_controller_and_lock():
    output = os.environ.get("SLOT_0192_PROOF_OUTPUT")
    assert (
        output
    ), "Supply the directory containing the independent slot 0192 replay report"
    proof = json.loads((Path(output) / "proof.json").read_text(encoding="utf-8"))
    candidate = (
        ROOT / "backend/supabase/baseline_v2_slots/V2_0192_special_offer_video.sql"
    )
    assert (
        proof["candidate_sha256"] == hashlib.sha256(candidate.read_bytes()).hexdigest()
    )
    assert proof["run_exit"] == 0
    assert proof["status"] == "PASS" and proof["cases"]
    assert all(case["status"] == "PASS" for case in proof["cases"])
    assert len(proof["replays"]) == 2
    assert proof["controller"]["apply_exact_next"] == "PASS"
    assert (
        proof["cleanup"]["stop_exit"] == 0
        and proof["cleanup"]["cluster_removed"]
        and proof["cleanup"]["port_closed"]
    )
