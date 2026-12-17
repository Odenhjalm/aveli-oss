from __future__ import annotations

import inspect
from pathlib import Path
from uuid import uuid4

import pytest

from app.services import account_deletion_service

pytestmark = pytest.mark.anyio("asyncio")

ROOT = Path(__file__).resolve().parents[2]


def test_retired_phase2_runtime_surfaces_remain_quarantined() -> None:
    route_source = (
        ROOT / "backend" / "app" / "routes" / "account_deletion.py"
    ).read_text(encoding="utf-8")

    assert '"/preflight"' in route_source
    assert '"/execute"' in route_source
    assert '"/status"' not in route_source
    assert '"/reauth"' not in route_source

    retired_service_symbols = (
        "issue_account_deletion_reauth_proof",
        "validate_account_deletion_reauth_proof",
        "_proof_token_hash",
    )
    for symbol in retired_service_symbols:
        assert not hasattr(account_deletion_service, symbol)


def test_phase2_proof_schema_remains_inert_locked_substrate() -> None:
    source = (
        ROOT
        / "backend"
        / "supabase"
        / "baseline_v2_slots"
        / "V2_0067_account_deletion_lifecycle_reauth.sql"
    ).read_text(encoding="utf-8")

    assert "create table app.account_deletion_reauth_proofs" in source
    assert "proof_token_hash" in source
    assert "revoke all on app.account_deletion_reauth_proofs from anon, authenticated" in source
    assert "grant select, insert, update on app.account_deletion_reauth_proofs to service_role" in source


async def test_current_lifecycle_projection_reads_canonical_snapshot(monkeypatch) -> None:
    user_id = str(uuid4())

    async def fake_snapshot(*, user_id=None, request_id=None):
        return {
            "request_id": None,
            "subject_user_id": user_id,
            "requested_by_user_id": None,
            "requested_at": None,
            "request_status": None,
            "subject_state": "active",
            "event_count": 0,
            "events": [],
            "active_refresh_tokens": 0,
            "active_user_devices": 0,
            "pending_notification_deliveries": 0,
            "pending_push_device_deliveries": 0,
        }

    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "fetch_account_deletion_lifecycle_snapshot",
        fake_snapshot,
    )

    projection = await account_deletion_service.build_account_deletion_lifecycle_projection(
        user_id=user_id
    )

    assert projection["status"] == "not_requested"
    assert projection["request_status"] is None
    assert "billing_resolution_status" not in projection
    source = inspect.getsource(
        account_deletion_service.build_account_deletion_lifecycle_projection
    )
    assert "fetch_account_deletion_lifecycle_snapshot" in source
    assert "read_lifecycle_projection" not in source
