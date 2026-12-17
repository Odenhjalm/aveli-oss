from __future__ import annotations

from uuid import uuid4

import pytest

from app.config import settings
from app.services import account_deletion_service

pytestmark = pytest.mark.anyio("asyncio")


async def test_duplicate_execute_for_tombstoned_subject_returns_lifecycle_replay(
    monkeypatch,
):
    user_id = str(uuid4())
    existing_request_id = str(uuid4())

    async def fake_projection(*, user_id=None, request_id=None):
        return {
            "request_id": existing_request_id,
            "subject_user_id": user_id,
            "requested_by_user_id": user_id,
            "status": "completed",
            "request_status": "completed",
            "request_status_drift": False,
            "subject_state": "tombstoned",
            "event_count": 5,
            "lifecycle_events": [
                "execution_started",
                "provider_auth_verified",
                "verification_completed",
                "execution_completed",
            ],
            "failure_reasons": [],
            "active_refresh_tokens": 0,
            "active_user_devices": 0,
            "pending_notification_deliveries": 0,
            "pending_push_device_deliveries": 0,
            "provider_auth_disabled": True,
            "provider_auth_verified": True,
            "verification_completed": True,
            "execution_completed": True,
            "operator_recovery_completed": False,
            "clear_auth": True,
            "route": "landing",
        }

    async def fail_second_saga(*args, **kwargs):
        raise AssertionError("replay must not start a second deletion saga")

    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_lifecycle_projection",
        fake_projection,
    )
    monkeypatch.setattr(
        account_deletion_service,
        "execute_self_service_deletion_saga",
        fail_second_saga,
    )

    result = await account_deletion_service.execute_or_replay_self_service_deletion_saga(
        {"id": user_id, "deletion_state": "tombstoned"},
        preflight_digest="a" * 64,
        premium_access_relinquish_acknowledged=True,
    )

    assert result["replay"] is True
    assert result["status"] == "completed"
    assert result["request_id"] == existing_request_id
    assert result["clear_auth"] is True
    assert result["route"] == "landing"


async def test_duplicate_execute_replays_completed_projection_despite_raw_executing_status(
    monkeypatch,
):
    user_id = str(uuid4())
    existing_request_id = str(uuid4())

    async def fake_projection(*, user_id=None, request_id=None):
        return {
            "request_id": existing_request_id,
            "subject_user_id": user_id,
            "requested_by_user_id": user_id,
            "status": "completed",
            "request_status": "executing",
            "request_status_drift": True,
            "subject_state": "tombstoned",
            "event_count": 6,
            "lifecycle_events": [
                "execution_started",
                "refresh_tokens_revoked",
                "provider_auth_verified",
                "verification_completed",
                "execution_completed",
                "request_status_synchronized",
            ],
            "failure_reasons": [],
            "active_refresh_tokens": 0,
            "active_user_devices": 0,
            "pending_notification_deliveries": 0,
            "pending_push_device_deliveries": 0,
            "provider_auth_disabled": True,
            "provider_auth_verified": True,
            "verification_completed": True,
            "execution_completed": True,
            "operator_recovery_completed": False,
            "clear_auth": True,
            "route": "landing",
        }

    async def fail_second_saga(*args, **kwargs):
        raise AssertionError("completed replay must not start a second saga")

    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_lifecycle_projection",
        fake_projection,
    )
    monkeypatch.setattr(
        account_deletion_service,
        "execute_self_service_deletion_saga",
        fail_second_saga,
    )

    result = await account_deletion_service.execute_or_replay_self_service_deletion_saga(
        {"id": user_id, "deletion_state": "tombstoned"},
        preflight_digest="d" * 64,
        premium_access_relinquish_acknowledged=True,
    )

    assert result["replay"] is True
    assert result["status"] == "completed"
    assert result["lifecycle_status"] == "completed"
    assert result["request_status"] == "executing"
    assert result["request_status_drift"] is True
    assert result["clear_auth"] is True
    assert result["route"] == "landing"


async def test_active_subject_with_existing_failed_execution_replays_recovery_required(
    monkeypatch,
):
    user_id = str(uuid4())
    existing_request_id = str(uuid4())

    async def fake_projection(*, user_id=None, request_id=None):
        return {
            "request_id": existing_request_id,
            "subject_user_id": user_id,
            "requested_by_user_id": user_id,
            "status": "recovery_required",
            "request_status": "failed",
            "request_status_drift": False,
            "subject_state": "tombstoned",
            "event_count": 4,
            "lifecycle_events": [
                "execution_started",
                "provider_auth_verification_failed",
                "execution_failed",
            ],
            "failure_reasons": ["provider_auth_verification_failed"],
            "active_refresh_tokens": 0,
            "active_user_devices": 0,
            "pending_notification_deliveries": 0,
            "pending_push_device_deliveries": 0,
            "provider_auth_disabled": True,
            "provider_auth_verified": False,
            "verification_completed": False,
            "execution_completed": False,
            "operator_recovery_completed": False,
            "clear_auth": True,
            "route": "landing",
        }

    async def fail_second_saga(*args, **kwargs):
        raise AssertionError("failed execution replay must not start another saga")

    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_lifecycle_projection",
        fake_projection,
    )
    monkeypatch.setattr(
        account_deletion_service,
        "execute_self_service_deletion_saga",
        fail_second_saga,
    )

    result = await account_deletion_service.execute_or_replay_self_service_deletion_saga(
        {"id": user_id, "deletion_state": "active"},
        preflight_digest="b" * 64,
        premium_access_relinquish_acknowledged=True,
    )

    assert result["replay"] is True
    assert result["status"] == "recovery_required"
    assert result["failure_reasons"] == ["provider_auth_verification_failed"]


async def test_active_subject_without_existing_request_delegates_to_saga(monkeypatch):
    user_id = str(uuid4())
    calls: list[str] = []

    async def fake_projection(*, user_id=None, request_id=None):
        return {
            "request_id": None,
            "subject_user_id": user_id,
            "status": "not_requested",
            "request_status": None,
            "request_status_drift": False,
            "subject_state": "active",
            "event_count": 0,
            "lifecycle_events": [],
            "failure_reasons": [],
            "active_refresh_tokens": 0,
            "active_user_devices": 0,
            "pending_notification_deliveries": 0,
            "pending_push_device_deliveries": 0,
            "provider_auth_disabled": False,
            "provider_auth_verified": False,
            "verification_completed": False,
            "execution_completed": False,
            "operator_recovery_completed": False,
            "clear_auth": True,
            "route": "landing",
        }

    async def fake_saga(
        current,
        *,
        preflight_digest,
        premium_access_relinquish_acknowledged,
    ):
        calls.append(preflight_digest)
        assert premium_access_relinquish_acknowledged is True
        return {
            "status": "completed",
            "request_id": str(uuid4()),
            "target_user_id": current["id"],
            "preflight_digest": preflight_digest,
            "clear_auth": True,
            "route": "landing",
            "replay": False,
            "lifecycle_status": "completed",
            "request_status": "completed",
            "request_status_drift": False,
            "subject_state": "tombstoned",
            "failure_reasons": [],
            "lifecycle_events": ["execution_completed"],
            "mutations_performed": [],
            "deletes_performed": False,
            "storage_removal_performed": False,
            "media_lifecycle_cleanup_requested": False,
            "provider_auth_action": "disabled",
            "verification": {},
        }

    monkeypatch.setattr(
        settings,
        "account_deletion_self_service_executor_enabled",
        True,
    )
    monkeypatch.setattr(
        settings,
        "account_deletion_self_service_pilot_subject_allowlist",
        user_id,
    )
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_lifecycle_projection",
        fake_projection,
    )
    monkeypatch.setattr(
        account_deletion_service,
        "execute_self_service_deletion_saga",
        fake_saga,
    )

    result = await account_deletion_service.execute_or_replay_self_service_deletion_saga(
        {"id": user_id, "deletion_state": "active"},
        preflight_digest="c" * 64,
        premium_access_relinquish_acknowledged=True,
    )

    assert calls == ["c" * 64]
    assert result["status"] == "completed"
