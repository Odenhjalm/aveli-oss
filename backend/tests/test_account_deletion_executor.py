from __future__ import annotations

from datetime import datetime, timezone
import inspect
from uuid import uuid4

import pytest
from fastapi import Request

from app.config import settings
from app.routes import operator as operator_routes
from app.services import account_deletion_service

pytestmark = pytest.mark.anyio("asyncio")


def _base_dry_run(target_id: str, *, auth_user_exists: bool = False) -> dict:
    dry_run = {
        "dry_run_generated_at": datetime.now(timezone.utc),
        "target": {
            "user_id": target_id,
            "auth_user_exists": auth_user_exists,
            "auth_subject_exists": True,
            "profile_exists": True,
            "auth_email": "target@example.test" if auth_user_exists else None,
            "subject_email": "target@example.test",
            "display_name": "Synthetic Target",
            "role": "learner",
            "onboarding_state": "completed",
            "subject_deletion_state": "active",
            "profile_deletion_state": "active",
        },
        "dependencies": [],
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
            "safe_to_execute_deletion": True,
            "execution_enabled": True,
            "execution_blockers": [],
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
        "actor_user_id": str(uuid4()),
    }
    dry_run["dry_run_digest"] = (
        account_deletion_service.compute_account_deletion_dry_run_digest(dry_run)
    )
    return dry_run


def _successful_mutation_result(request_id: str, media_id: str) -> dict:
    return {
        "request_id": request_id,
        "lifecycle_events": [
            "execution_started",
            "refresh_tokens_revoked",
            "profile_media_detached",
            "profile_anonymized",
            "app_subject_tombstoned",
        ],
        "mutations_performed": [
            "refresh_tokens_revoked",
            "profile_media_placements_detached",
            "profile_anonymized",
            "auth_subject_tombstoned",
        ],
        "target_media_asset_ids": [media_id],
        "target_media_asset_proofs": {
            media_id: ["owner_user_id", "profile_media_placement"],
        },
        "detached_media_asset_ids": [media_id],
        "target_media_asset_count_before": 1,
        "media_pipeline_event_count_before": 2,
        "auth_events_subject_count_before": 3,
        "auth_events_actor_count_before": 4,
        "refresh_tokens_revoked": 2,
        "active_refresh_tokens_before": 1,
        "profile_anonymized": True,
        "subject_tombstoned": True,
    }


def _successful_cleanup_report(media_id: str) -> dict:
    return {
        "status": "completed",
        "requested_asset_count": 1,
        "eligible_asset_count": 1,
        "deleted_asset_count": 1,
        "blocked_asset_count": 0,
        "skipped_retained_asset_count": 0,
        "deleted_object_count": 2,
        "remaining_object_count": 0,
        "failed_object_count": 0,
        "storage_removal_performed": True,
        "blocked_assets": [],
        "skipped_assets": [],
        "spool_cleanup_failures": [],
        "storage_cleanup": {
            "deleted": [
                {"target_hash": f"deleted-{media_id}"},
                {"target_hash": f"derived-{media_id}"},
            ],
            "remaining": [],
        },
    }


def _failed_cleanup_report(media_id: str, *, reason: str = "storage_remaining") -> dict:
    return {
        "status": "failed",
        "requested_asset_count": 1,
        "eligible_asset_count": 1,
        "deleted_asset_count": 0,
        "blocked_asset_count": 0,
        "skipped_retained_asset_count": 0,
        "deleted_object_count": 0,
        "remaining_object_count": 1,
        "failed_object_count": 1,
        "storage_removal_performed": False,
        "blocked_assets": [],
        "skipped_assets": [],
        "spool_cleanup_failures": [],
        "storage_cleanup": {
            "deleted": [],
            "remaining": [{"target_hash": f"{reason}-{media_id}"}],
        },
    }


def _verified(provider_auth_disabled: bool | None = None) -> dict:
    return {
        "subject_tombstoned": True,
        "profile_anonymized": True,
        "active_refresh_tokens": 0,
        "profile_media_placements": 0,
        "media_assets_preserved": True,
        "storage_references_preserved": True,
        "auth_events_preserved": True,
        "media_pipeline_events_preserved": True,
        "provider_auth_disabled": provider_auth_disabled,
        "verified": True,
        "failures": [],
    }


async def test_operator_account_deletion_execute_requires_admin(async_client):
    response = await async_client.post(
        f"/operator/users/{uuid4()}/deletion/execute",
        json={"dry_run_digest": "a" * 64},
    )

    assert response.status_code in {401, 403}


async def test_enabled_executor_requires_admin_authority(async_client, monkeypatch):
    target_id = uuid4()

    async def fake_get_current_user(request: Request, token: str):
        assert isinstance(request, Request)
        assert token == "learner-token"
        return {"id": str(uuid4()), "role": "learner"}

    async def fake_require_admin(current: dict):
        raise operator_routes.HTTPException(status_code=403, detail="admin_required")

    async def fail_execute(*args, **kwargs):
        raise AssertionError("non-admin must not enter execution service")

    monkeypatch.setattr(settings, "account_deletion_executor_enabled", True)
    monkeypatch.setattr(operator_routes, "get_current_user", fake_get_current_user)
    monkeypatch.setattr(operator_routes, "require_admin", fake_require_admin)
    monkeypatch.setattr(
        account_deletion_service,
        "execute_account_deletion",
        fail_execute,
    )

    response = await async_client.post(
        f"/operator/users/{target_id}/deletion/execute",
        json={"dry_run_digest": "a" * 64},
        headers={"Authorization": "Bearer learner-token"},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "admin_required"


async def test_executor_disabled_by_default_performs_zero_writes(
    async_client,
    monkeypatch,
):
    target_id = uuid4()
    called = False

    async def fail_execute(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("disabled route must not enter execution service")

    async def fail_get_current_user(*args, **kwargs):
        raise AssertionError("disabled route must not resolve app auth")

    monkeypatch.setattr(settings, "account_deletion_executor_enabled", False)
    monkeypatch.setattr(
        account_deletion_service,
        "execute_account_deletion",
        fail_execute,
    )
    monkeypatch.setattr(operator_routes, "get_current_user", fail_get_current_user)
    response = await async_client.post(
        f"/operator/users/{target_id}/deletion/execute",
        json={"dry_run_digest": "a" * 64},
        headers={"Authorization": "Bearer inert-token"},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "account_deletion_executor_disabled"
    assert called is False


async def test_executor_blocks_self_deletion_before_service(
    async_client,
    monkeypatch,
):
    target_id = uuid4()

    async def fail_execute(*args, **kwargs):
        raise AssertionError("self-deletion must not enter execution service")

    async def fake_get_current_user(request: Request, token: str):
        assert isinstance(request, Request)
        assert token == "inert-token"
        return {"id": str(target_id), "role": "admin"}

    async def fake_require_admin(current: dict):
        return current

    monkeypatch.setattr(settings, "account_deletion_executor_enabled", True)
    monkeypatch.setattr(
        account_deletion_service,
        "execute_account_deletion",
        fail_execute,
    )
    monkeypatch.setattr(operator_routes, "get_current_user", fake_get_current_user)
    monkeypatch.setattr(operator_routes, "require_admin", fake_require_admin)
    response = await async_client.post(
        f"/operator/users/{target_id}/deletion/execute",
        json={"dry_run_digest": "a" * 64},
        headers={"Authorization": "Bearer inert-token"},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "account_deletion_self_deletion_forbidden"


async def test_stale_dry_run_digest_blocks_before_mutation(monkeypatch):
    target_id = str(uuid4())
    actor_id = str(uuid4())
    dry_run = _base_dry_run(target_id)

    async def fake_dry_run(*, user_id, actor_user_id):
        return dry_run

    async def fail_mutation(*args, **kwargs):
        raise AssertionError("stale digest must not mutate")

    monkeypatch.setattr(settings, "account_deletion_executor_enabled", True)
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "execute_account_deletion_app_mutations",
        fail_mutation,
    )

    with pytest.raises(
        account_deletion_service.AccountDeletionExecutionBlocked,
        match="dry_run_digest_mismatch",
    ):
        await account_deletion_service.execute_account_deletion(
            user_id=target_id,
            actor_user_id=actor_id,
            dry_run_digest="b" * 64,
            provider_auth_missing_confirmed=True,
        )


async def test_synthetic_enabled_execution_orchestrates_safe_app_mutations(
    monkeypatch,
):
    target_id = str(uuid4())
    actor_id = str(uuid4())
    request_id = str(uuid4())
    media_id = str(uuid4())
    dry_run = _base_dry_run(target_id)
    appended_events: list[str] = []
    cleanup_calls: list[dict] = []

    async def fake_dry_run(*, user_id, actor_user_id):
        return dry_run

    async def fake_mutation(*args, **kwargs):
        return _successful_mutation_result(request_id, media_id)

    async def fake_append_event(**kwargs):
        appended_events.append(kwargs["event_type"])
        return str(uuid4())

    async def fake_cleanup(**kwargs):
        cleanup_calls.append(kwargs)
        return _successful_cleanup_report(media_id)

    async def fake_verify(**kwargs):
        assert kwargs["expected_media_asset_count"] == 0
        assert kwargs["expected_auth_events_subject_count"] == 3
        assert kwargs["expected_auth_events_actor_count"] == 4
        assert kwargs["expected_media_pipeline_event_count"] == 2
        assert kwargs["storage_reference_pairs"] == []
        return _verified(provider_auth_disabled=None)

    monkeypatch.setattr(settings, "account_deletion_executor_enabled", True)
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "execute_account_deletion_app_mutations",
        fake_mutation,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "append_account_deletion_event",
        fake_append_event,
    )
    monkeypatch.setattr(
        account_deletion_service.media_cleanup,
        "cleanup_account_deletion_personal_profile_media",
        fake_cleanup,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "verify_account_deletion_execution",
        fake_verify,
    )

    result = await account_deletion_service.execute_account_deletion(
        user_id=target_id,
        actor_user_id=actor_id,
        dry_run_digest=dry_run["dry_run_digest"],
        provider_auth_missing_confirmed=True,
    )

    assert result["request_id"] == request_id
    assert result["verification"]["verified"] is True
    assert result["verification"]["auth_events_preserved"] is True
    assert result["verification"]["media_pipeline_events_preserved"] is True
    assert result["storage_removal_performed"] is True
    assert result["personal_media_cleanup"]["status"] == "completed"
    assert result["deletes_performed"] is False
    assert "auth_subject_tombstoned" in result["mutations_performed"]
    assert "profile_anonymized" in result["mutations_performed"]
    assert "refresh_tokens_revoked" in result["mutations_performed"]
    assert "profile_media_placements_detached" in result["mutations_performed"]
    assert cleanup_calls == [
        {
            "subject_user_id": target_id,
            "media_asset_ids": [media_id],
            "ownership_proofs": {
                media_id: ["owner_user_id", "profile_media_placement"],
            },
        }
    ]
    assert appended_events == [
        "provider_auth_missing_tolerated",
        "media_lifecycle_cleanup_requested",
        "media_lifecycle_cleanup_requested",
        "verification_completed",
        "execution_completed",
    ]


async def test_provider_auth_user_is_disabled_when_authority_exists(monkeypatch):
    target_id = str(uuid4())
    actor_id = str(uuid4())
    request_id = str(uuid4())
    media_id = str(uuid4())
    dry_run = _base_dry_run(target_id, auth_user_exists=True)
    disabled_users: list[str] = []
    appended_events: list[str] = []

    async def fake_dry_run(*, user_id, actor_user_id):
        return dry_run

    async def fake_mutation(*args, **kwargs):
        return _successful_mutation_result(request_id, media_id)

    async def fake_append_event(**kwargs):
        appended_events.append(kwargs["event_type"])
        return str(uuid4())

    async def fake_disable_user(user_id: str, **kwargs):
        disabled_users.append(user_id)
        return {"id": user_id}

    async def fake_cleanup(**kwargs):
        return _successful_cleanup_report(media_id)

    async def fake_verify(**kwargs):
        return _verified(provider_auth_disabled=True)

    monkeypatch.setattr(settings, "account_deletion_executor_enabled", True)
    monkeypatch.setattr(settings, "supabase_url", "https://sample-bde39a.example.invalid")
    monkeypatch.setattr(settings, "supabase_service_role_key", "service-role")
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "execute_account_deletion_app_mutations",
        fake_mutation,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "append_account_deletion_event",
        fake_append_event,
    )
    monkeypatch.setattr(
        account_deletion_service.supabase_auth,
        "disable_user",
        fake_disable_user,
    )
    monkeypatch.setattr(
        account_deletion_service.media_cleanup,
        "cleanup_account_deletion_personal_profile_media",
        fake_cleanup,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "verify_account_deletion_execution",
        fake_verify,
    )

    result = await account_deletion_service.execute_account_deletion(
        user_id=target_id,
        actor_user_id=actor_id,
        dry_run_digest=dry_run["dry_run_digest"],
    )

    assert disabled_users == [target_id]
    assert result["provider_auth_action"] == "disabled"
    assert result["verification"]["provider_auth_disabled"] is True
    assert "provider_auth_disabled" in appended_events


async def test_post_execution_verification_failure_fails_closed(monkeypatch):
    target_id = str(uuid4())
    actor_id = str(uuid4())
    request_id = str(uuid4())
    media_id = str(uuid4())
    dry_run = _base_dry_run(target_id)
    appended_events: list[str] = []

    async def fake_dry_run(*, user_id, actor_user_id):
        return dry_run

    async def fake_mutation(*args, **kwargs):
        return _successful_mutation_result(request_id, media_id)

    async def fake_append_event(**kwargs):
        appended_events.append(kwargs["event_type"])
        return str(uuid4())

    async def fake_cleanup(**kwargs):
        return _successful_cleanup_report(media_id)

    async def fake_verify(**kwargs):
        verification = _verified(provider_auth_disabled=None)
        verification["verified"] = False
        verification["failures"] = ["subject_tombstone_not_proven"]
        verification["subject_tombstoned"] = False
        return verification

    monkeypatch.setattr(settings, "account_deletion_executor_enabled", True)
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "execute_account_deletion_app_mutations",
        fake_mutation,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "append_account_deletion_event",
        fake_append_event,
    )
    monkeypatch.setattr(
        account_deletion_service.media_cleanup,
        "cleanup_account_deletion_personal_profile_media",
        fake_cleanup,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "verify_account_deletion_execution",
        fake_verify,
    )

    with pytest.raises(
        account_deletion_service.AccountDeletionExecutionVerificationFailed,
        match="post_execution_verification_failed",
    ):
        await account_deletion_service.execute_account_deletion(
            user_id=target_id,
            actor_user_id=actor_id,
            dry_run_digest=dry_run["dry_run_digest"],
            provider_auth_missing_confirmed=True,
        )

    assert "post_execution_verification_failed" in appended_events
    assert "execution_completed" not in appended_events


async def test_personal_media_cleanup_failure_blocks_completion(monkeypatch):
    target_id = str(uuid4())
    actor_id = str(uuid4())
    request_id = str(uuid4())
    media_id = str(uuid4())
    dry_run = _base_dry_run(target_id)
    appended_events: list[str] = []
    status_syncs: list[str] = []

    async def fake_dry_run(*, user_id, actor_user_id):
        return dry_run

    async def fake_mutation(*args, **kwargs):
        return _successful_mutation_result(request_id, media_id)

    async def fake_append_event(**kwargs):
        appended_events.append(kwargs["event_type"])
        return str(uuid4())

    async def fake_cleanup(**kwargs):
        return _failed_cleanup_report(media_id)

    async def fail_verify(**kwargs):
        raise AssertionError("cleanup failure must block post-execution verification")

    async def fake_status_sync(**kwargs):
        status_syncs.append(kwargs["request_status"])

    monkeypatch.setattr(settings, "account_deletion_executor_enabled", True)
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "execute_account_deletion_app_mutations",
        fake_mutation,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "append_account_deletion_event",
        fake_append_event,
    )
    monkeypatch.setattr(
        account_deletion_service.media_cleanup,
        "cleanup_account_deletion_personal_profile_media",
        fake_cleanup,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "verify_account_deletion_execution",
        fail_verify,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "synchronize_account_deletion_request_status",
        fake_status_sync,
    )

    with pytest.raises(
        account_deletion_service.AccountDeletionExecutionVerificationFailed,
        match="personal_media_cleanup_failed",
    ):
        await account_deletion_service.execute_account_deletion(
            user_id=target_id,
            actor_user_id=actor_id,
            dry_run_digest=dry_run["dry_run_digest"],
            provider_auth_missing_confirmed=True,
        )

    assert appended_events == [
        "provider_auth_missing_tolerated",
        "media_lifecycle_cleanup_requested",
        "execution_failed",
    ]
    assert status_syncs == ["failed"]
    assert "verification_completed" not in appended_events
    assert "execution_completed" not in appended_events


def test_executor_source_introduces_no_forbidden_hard_delete_paths():
    service_source = inspect.getsource(account_deletion_service).lower()
    repo_source = inspect.getsource(
        account_deletion_service.account_deletion_repo
    ).lower()
    combined = f"{service_source}\n{repo_source}"

    assert "delete_user(" not in combined
    assert "delete from app.auth_subjects" not in combined
    assert "delete from app.auth_events" not in combined
    assert "delete from app.media_assets" not in combined
    assert "delete from app.media_pipeline_events" not in combined
    assert "delete from storage.objects" not in combined
