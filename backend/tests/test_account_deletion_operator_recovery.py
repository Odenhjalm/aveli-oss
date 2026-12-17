from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi import HTTPException

from app import permissions
from app.main import app
from app.services import account_deletion_service

pytestmark = pytest.mark.anyio("asyncio")


async def _verified_diploma_recovery(**kwargs):
    return {"verified": True, "failures": [], "original_receipt_valid": True}


def test_operator_recovery_routes_are_registered():
    routes = {
        getattr(route, "path", "")
        for route in app.routes
        if getattr(route, "path", "").startswith("/operator")
    }

    assert "/operator/account-deletion/requests/{request_id}/lifecycle" in routes
    assert "/operator/users/{user_id}/deletion/lifecycle" in routes
    assert "/operator/account-deletion/requests/stuck" in routes
    assert (
        "/operator/account-deletion/requests/{request_id}/retry-provider-auth-disable"
        in routes
    )
    assert "/operator/account-deletion/requests/{request_id}/retry-verification" in routes
    assert "/operator/account-deletion/requests/{request_id}/mark-recovered" in routes


async def test_non_admin_cannot_access_operator_lifecycle_routes(
    async_client,
    monkeypatch,
):
    request_id = str(uuid4())
    user_id = str(uuid4())
    service_calls: list[str] = []

    async def deny_admin():
        raise HTTPException(status_code=403, detail="admin_required")

    async def fail_service(*args, **kwargs):
        service_calls.append("called")
        raise AssertionError("operator lifecycle service must not be called")

    monkeypatch.setattr(
        account_deletion_service,
        "list_stuck_account_deletion_requests",
        fail_service,
    )
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_lifecycle_projection",
        fail_service,
    )
    app.dependency_overrides[permissions.require_admin] = deny_admin
    try:
        responses = [
            await async_client.get("/operator/account-deletion/requests/stuck"),
            await async_client.get(
                f"/operator/account-deletion/requests/{request_id}/lifecycle"
            ),
            await async_client.get(
                f"/operator/users/{user_id}/deletion/lifecycle"
            ),
        ]
    finally:
        app.dependency_overrides.pop(permissions.require_admin, None)

    assert [response.status_code for response in responses] == [403, 403, 403]
    assert service_calls == []


async def test_non_admin_cannot_call_operator_recovery_routes(
    async_client,
    monkeypatch,
):
    request_id = str(uuid4())
    service_calls: list[str] = []

    async def deny_admin():
        raise HTTPException(status_code=403, detail="admin_required")

    async def fail_service(*args, **kwargs):
        service_calls.append("called")
        raise AssertionError("operator recovery service must not be called")

    monkeypatch.setattr(
        account_deletion_service,
        "retry_provider_auth_disable",
        fail_service,
    )
    monkeypatch.setattr(
        account_deletion_service,
        "retry_account_deletion_verification",
        fail_service,
    )
    monkeypatch.setattr(
        account_deletion_service,
        "mark_account_deletion_operator_recovered",
        fail_service,
    )
    app.dependency_overrides[permissions.require_admin] = deny_admin
    try:
        responses = [
            await async_client.post(
                f"/operator/account-deletion/requests/{request_id}/retry-provider-auth-disable"
            ),
            await async_client.post(
                f"/operator/account-deletion/requests/{request_id}/retry-verification"
            ),
            await async_client.post(
                f"/operator/account-deletion/requests/{request_id}/mark-recovered",
                json={"recovery_note": "unauthorized test"},
            ),
        ]
    finally:
        app.dependency_overrides.pop(permissions.require_admin, None)

    assert [response.status_code for response in responses] == [403, 403, 403]
    assert service_calls == []


async def test_retry_provider_auth_disable_appends_verified_evidence(monkeypatch):
    request_id = str(uuid4())
    subject_user_id = str(uuid4())
    actor_user_id = str(uuid4())
    events: list[str] = []

    async def fake_request(request_id):
        return {
            "request_id": str(request_id),
            "subject_user_id": subject_user_id,
            "request_status": "failed",
        }

    async def fake_append(**kwargs):
        events.append(kwargs["event_type"])
        return str(uuid4())

    async def fake_disable_user(user_id, **kwargs):
        assert user_id == subject_user_id
        return {"id": user_id}

    async def fake_verify_disabled(user_id):
        assert user_id == subject_user_id
        return {"verified": True, "banned_until": "2999-01-01T00:00:00+00:00"}

    async def fake_projection(*, request_id=None, user_id=None):
        return {
            "request_id": str(request_id),
            "subject_user_id": subject_user_id,
            "status": "recovery_required",
            "request_status": "failed",
            "request_status_drift": False,
            "subject_state": "tombstoned",
            "lifecycle_events": events,
            "failure_reasons": [],
            "active_refresh_tokens": 0,
            "active_user_devices": 0,
            "pending_notification_deliveries": 0,
            "pending_push_device_deliveries": 0,
            "provider_auth_disabled": True,
            "provider_auth_verified": True,
        }

    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "fetch_account_deletion_request",
        fake_request,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "append_account_deletion_event",
        fake_append,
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
        account_deletion_service,
        "build_account_deletion_lifecycle_projection",
        fake_projection,
    )

    result = await account_deletion_service.retry_provider_auth_disable(
        request_id=request_id,
        actor_user_id=actor_user_id,
    )

    assert result["provider_auth_verified"] is True
    assert events == [
        "operator_recovery_started",
        "provider_auth_disabled",
        "provider_auth_verified",
    ]


async def test_retry_verification_blocks_when_notification_work_remains(monkeypatch):
    monkeypatch.setattr(account_deletion_service.account_deletion_repo,
                        "verify_account_deletion_diploma_recovery", _verified_diploma_recovery)
    request_id = str(uuid4())
    subject_user_id = str(uuid4())
    actor_user_id = str(uuid4())
    events: list[str] = []
    statuses: list[str] = []

    async def fake_request(request_id):
        return {
            "request_id": str(request_id),
            "subject_user_id": subject_user_id,
            "request_status": "failed",
        }

    async def fake_append(**kwargs):
        events.append(kwargs["event_type"])
        return str(uuid4())

    async def fake_status_sync(**kwargs):
        statuses.append(kwargs["request_status"])

    async def fake_projection(*, request_id=None, user_id=None):
        return {
            "request_id": str(request_id),
            "subject_user_id": subject_user_id,
            "status": "recovery_required",
            "request_status": "failed",
            "request_status_drift": False,
            "subject_state": "tombstoned",
            "lifecycle_events": ["provider_auth_verified"],
            "failure_reasons": [],
            "active_refresh_tokens": 0,
            "active_user_devices": 0,
            "pending_notification_deliveries": 1,
            "pending_push_device_deliveries": 0,
            "provider_auth_disabled": True,
            "provider_auth_verified": True,
        }

    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "fetch_account_deletion_request",
        fake_request,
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
        account_deletion_service,
        "build_account_deletion_lifecycle_projection",
        fake_projection,
    )

    with pytest.raises(
        account_deletion_service.AccountDeletionExecutionVerificationFailed
    ) as exc_info:
        await account_deletion_service.retry_account_deletion_verification(
            request_id=request_id,
            actor_user_id=actor_user_id,
        )

    assert exc_info.value.code == "operator_retry_verification_failed"
    assert "pending_notification_deliveries_remain" in exc_info.value.details["failures"]
    assert statuses == ["failed"]
    assert events == [
        "operator_recovery_started",
        "post_execution_verification_failed",
    ]


async def test_mark_recovered_never_reactivates_user_and_requires_projection_proof(
    monkeypatch,
):
    monkeypatch.setattr(account_deletion_service.account_deletion_repo,
                        "verify_account_deletion_diploma_recovery", _verified_diploma_recovery)
    request_id = str(uuid4())
    subject_user_id = str(uuid4())
    actor_user_id = str(uuid4())
    events: list[str] = []
    statuses: list[str] = []

    async def fake_request(request_id):
        return {
            "request_id": str(request_id),
            "subject_user_id": subject_user_id,
            "request_status": "failed",
        }

    async def fake_append(**kwargs):
        events.append(kwargs["event_type"])
        return str(uuid4())

    async def fake_status_sync(**kwargs):
        statuses.append(kwargs["request_status"])

    async def fake_projection(*, request_id=None, user_id=None):
        return {
            "request_id": str(request_id),
            "subject_user_id": subject_user_id,
            "status": "completed",
            "request_status": "completed",
            "request_status_drift": False,
            "subject_state": "tombstoned",
            "lifecycle_events": [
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
        }

    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "fetch_account_deletion_request",
        fake_request,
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
        account_deletion_service,
        "build_account_deletion_lifecycle_projection",
        fake_projection,
    )

    result = await account_deletion_service.mark_account_deletion_operator_recovered(
        request_id=request_id,
        actor_user_id=actor_user_id,
        recovery_note="verified by test",
    )

    assert result["subject_state"] == "tombstoned"
    assert statuses == ["completed"]
    assert events == ["operator_recovery_started", "operator_recovery_completed"]
