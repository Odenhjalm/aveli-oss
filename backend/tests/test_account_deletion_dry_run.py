from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app import permissions
from app.main import app
from app.services import account_deletion_service

pytestmark = pytest.mark.anyio("asyncio")


async def test_operator_account_deletion_dry_run_requires_admin(async_client):
    response = await async_client.post(
        f"/operator/users/{uuid4()}/deletion/dry-run",
    )

    assert response.status_code in {401, 403}


async def test_operator_account_deletion_dry_run_is_read_only_shape(
    async_client,
    monkeypatch,
):
    admin_id = str(uuid4())
    target_id = uuid4()
    calls: list[tuple[str, str]] = []

    async def fake_build_account_deletion_dry_run(*, user_id, actor_user_id):
        calls.append((str(user_id), str(actor_user_id)))
        return {
            "dry_run_digest": "a" * 64,
            "dry_run_generated_at": datetime.now(timezone.utc),
            "target": {
                "user_id": target_id,
                "auth_user_exists": False,
                "auth_subject_exists": True,
                "profile_exists": True,
                "auth_email": None,
                "subject_email": "target@example.test",
                "display_name": "Target",
                "role": "teacher",
                "onboarding_state": "completed",
                "subject_deletion_state": "active",
                "profile_deletion_state": "active",
            },
            "dependencies": [
                {
                    "surface": "app.refresh_tokens",
                    "classification": "HARD_DELETE_SAFE",
                    "row_count": 2,
                    "blocking": False,
                    "note": "future execution must revoke tokens",
                }
            ],
            "media_assets": [],
            "storage_references": [],
            "storage_catalog_available": True,
            "foreign_keys": [],
            "soft_references": [],
            "append_only_evidence": {
                "app_auth_events_subject_count": 0,
                "app_auth_events_actor_count": 0,
                "app_media_pipeline_events_count": 0,
                "auth_events_preserved_by_tombstone_model": True,
                "media_pipeline_events_append_only_preserved": True,
            },
            "readiness": {
                "safe_to_open_deletion_request": True,
                "safe_to_execute_deletion": False,
                "execution_enabled": False,
                "execution_blockers": [
                    "destructive_account_deletion_execution_not_implemented"
                ],
                "stop_conditions": [],
            },
            "mutation_policy": {
                "mutation_mode": "dry_run_only",
                "mutations_performed": [],
                "deletes_performed": False,
                "anonymization_performed": False,
                "token_revocation_performed": False,
                "storage_removal_performed": False,
            },
        }

    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_build_account_deletion_dry_run,
        raising=True,
    )
    app.dependency_overrides[permissions.require_admin] = lambda: {"id": admin_id}
    try:
        response = await async_client.post(
            f"/operator/users/{target_id}/deletion/dry-run",
        )
    finally:
        app.dependency_overrides.pop(permissions.require_admin, None)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert calls == [(str(target_id), admin_id)]
    assert payload["target"]["user_id"] == str(target_id)
    assert payload["readiness"]["execution_enabled"] is False
    assert payload["readiness"]["safe_to_execute_deletion"] is False
    assert payload["mutation_policy"] == {
        "mutation_mode": "dry_run_only",
        "mutations_performed": [],
        "deletes_performed": False,
        "anonymization_performed": False,
        "token_revocation_performed": False,
        "storage_removal_performed": False,
    }
