from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.config import settings
from app.services import account_deletion_service
from .test_self_service_account_deletion import _base_dry_run, _verification

pytestmark = pytest.mark.anyio("asyncio")


async def test_self_service_saga_fails_closed_when_provider_disable_is_not_verified(
    monkeypatch,
):
    user_id = str(uuid4())
    request_id = str(uuid4())
    dry_run = _base_dry_run(user_id)
    events: list[str] = []
    statuses: list[str] = []

    async def fake_dry_run(*, user_id, actor_user_id):
        return dry_run

    async def fake_mutations(**kwargs):
        return {
            "request_id": request_id,
            "lifecycle_events": ["execution_started", "refresh_tokens_revoked"],
            "mutations_performed": ["auth_subject_deletion_requested"],
            "target_media_asset_ids": [],
            "detached_media_asset_ids": [],
            "target_media_asset_count_before": 0,
            "media_pipeline_event_count_before": 0,
            "auth_events_subject_count_before": 0,
            "auth_events_actor_count_before": 0,
        }

    async def fake_append(**kwargs):
        events.append(kwargs["event_type"])
        return str(uuid4())

    async def fake_disable_user(*args, **kwargs):
        return {"id": user_id}

    async def fake_verify_disabled(*args, **kwargs):
        return {"verified": False, "banned_until": None}

    async def fake_status_sync(**kwargs):
        statuses.append(kwargs["request_status"])

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    monkeypatch.setattr(
        settings,
        "account_deletion_self_service_pilot_subject_allowlist",
        user_id,
    )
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
        fake_mutations,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "append_account_deletion_event",
        fake_append,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "synchronize_account_deletion_request_status",
        fake_status_sync,
    )
    monkeypatch.setattr(
        account_deletion_service.supabase_auth,
        "disable_user",
        fake_disable_user,
    )
    monkeypatch.setattr(
        account_deletion_service.supabase_auth,
        "verify_user_disabled_for_account_deletion",
        fake_verify_disabled,
    )

    with pytest.raises(
        account_deletion_service.AccountDeletionExecutionVerificationFailed
    ) as exc_info:
        await account_deletion_service.execute_self_service_deletion_saga(
            {"id": user_id},
            preflight_digest=dry_run["dry_run_digest"],
            premium_access_relinquish_acknowledged=True,
        )

    assert exc_info.value.code == "provider_auth_verification_failed"
    assert statuses == ["failed"]
    assert events == [
        "provider_auth_disabled",
        "provider_auth_verification_failed",
    ]


async def test_self_service_saga_passes_provider_verified_to_execution_verification(
    monkeypatch,
):
    user_id = str(uuid4())
    request_id = str(uuid4())
    dry_run = _base_dry_run(user_id)
    verify_kwargs: dict[str, object] = {}

    async def fake_dry_run(*, user_id, actor_user_id):
        return dry_run

    async def fake_mutations(**kwargs):
        return {
            "request_id": request_id,
            "lifecycle_events": ["execution_started", "refresh_tokens_revoked"],
            "mutations_performed": ["auth_subject_deletion_requested"],
            "target_media_asset_ids": [],
            "detached_media_asset_ids": [],
            "target_media_asset_count_before": 0,
            "media_pipeline_event_count_before": 0,
            "auth_events_subject_count_before": 0,
            "auth_events_actor_count_before": 0,
        }

    async def fake_append(**kwargs):
        return str(uuid4())

    async def fake_disable_user(*args, **kwargs):
        return {"id": user_id}

    async def fake_verify_disabled(*args, **kwargs):
        return {
            "verified": True,
            "banned_until": datetime.now(timezone.utc).isoformat(),
        }

    async def fake_verify(**kwargs):
        verify_kwargs.update(kwargs)
        return _verification(provider_auth_disabled=True)

    async def fake_status_sync(**kwargs):
        return None

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    monkeypatch.setattr(
        settings,
        "account_deletion_self_service_pilot_subject_allowlist",
        user_id,
    )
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
        fake_mutations,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "append_account_deletion_event",
        fake_append,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "synchronize_account_deletion_request_status",
        fake_status_sync,
    )
    monkeypatch.setattr(
        account_deletion_service.supabase_auth,
        "disable_user",
        fake_disable_user,
    )
    monkeypatch.setattr(
        account_deletion_service.supabase_auth,
        "verify_user_disabled_for_account_deletion",
        fake_verify_disabled,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "verify_account_deletion_execution",
        fake_verify,
    )

    result = await account_deletion_service.execute_self_service_deletion_saga(
        {"id": user_id},
        preflight_digest=dry_run["dry_run_digest"],
        premium_access_relinquish_acknowledged=True,
    )

    assert result["status"] == "completed"
    assert verify_kwargs["provider_auth_verified"] is True
