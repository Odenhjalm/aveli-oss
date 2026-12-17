"""Source CI must verify the inventory without starting a database."""

from pathlib import Path
import ast
import json

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_workflow_runs_offline_source_checks_without_credentials():
    workflow = (ROOT / ".github/workflows/checks.yml").read_text()
    assert "contents: read" in workflow
    assert "persist-credentials: false" in workflow
    assert "python3 -IB tools/check_source.py" in workflow
    for private_input in ("secrets.", "DATABASE_URL", "POSTGRES_DB", "BASELINE_PROFILE", "services:"):
        assert private_input not in workflow


def test_inventory_does_not_authorize_replay():
    manifest = ROOT / "backend/supabase/baseline_v2_slots.lock.json"
    payload = json.loads(manifest.read_bytes())
    assert payload["status"] == "SOURCE_ONLY"
    assert payload["verification"]["replay"] == "NOT_MEASURED"
    assert len(payload["slots"]) == 231
    assert len(payload["local_dev_substrate_files"]) == 2

    # Exercise the actual admission check without importing provider adapters.
    tree = ast.parse((ROOT / "backend/bootstrap/baseline_v2.py").read_bytes())
    gate = next(n for n in tree.body if getattr(n, "name", "") == "_load_v2_lock")
    scope = {"json": json, "BASELINE_V2_LOCK_FILE": manifest, "BaselineV2Error": RuntimeError}
    exec(compile(ast.Module(body=[gate], type_ignores=[]), "baseline_v2.py", "exec"), scope)
    with pytest.raises(RuntimeError, match="no measured runtime attestation"):
        scope["_load_v2_lock"]()
