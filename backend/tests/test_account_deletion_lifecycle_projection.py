from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import inspect
import pytest

from app.repositories import account_deletion as account_deletion_repo
from app.schemas.account_deletion import AccountDeletionLifecycleProjection
from app.services import account_deletion_service

pytestmark = pytest.mark.anyio("asyncio")


async def test_lifecycle_projection_derives_completed_from_events_and_counts(
    monkeypatch,
):
    user_id = str(uuid4())
    request_id_value = str(uuid4())
    requested_at = datetime(2026, 6, 23, 10, 0, tzinfo=timezone.utc)
    started_at = datetime(2026, 6, 23, 10, 1, tzinfo=timezone.utc)
    verified_at = datetime(2026, 6, 23, 10, 6, tzinfo=timezone.utc)
    completed_at = datetime(2026, 6, 23, 10, 7, tzinfo=timezone.utc)

    async def fake_snapshot(*, user_id=None, request_id=None):
        return {
            "request_id": request_id_value,
            "subject_user_id": user_id,
            "requested_by_user_id": user_id,
            "requested_at": requested_at,
            "request_status": "completed",
            "subject_state": "tombstoned",
            "event_count": 5,
            "events": [
                {
                    "event_type": "execution_started",
                    "event_metadata": {},
                    "created_at": started_at,
                },
                {"event_type": "provider_auth_verified", "event_metadata": {}},
                {
                    "event_type": "notification_delivery_suppressed",
                    "event_metadata": {},
                },
                {
                    "event_type": "verification_completed",
                    "event_metadata": {},
                    "created_at": verified_at,
                },
                {
                    "event_type": "execution_completed",
                    "event_metadata": {},
                    "created_at": completed_at,
                },
            ],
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

    projection = (
        await account_deletion_service.build_account_deletion_lifecycle_projection(
            user_id=user_id,
        )
    )

    assert projection["status"] == "completed"
    assert projection["request_status_drift"] is False
    assert projection["provider_auth_verified"] is True
    assert projection["requested_at"] == requested_at
    assert projection["first_event_at"] == started_at
    assert projection["last_event_at"] == completed_at
    assert projection["completed_at"] == completed_at
    assert projection["stopped_at"] is None
    response = AccountDeletionLifecycleProjection.model_validate(projection)
    assert response.completed_at == completed_at


async def test_lifecycle_projection_completed_truth_overrides_raw_executing_index(
    monkeypatch,
):
    user_id = str(uuid4())
    request_id_value = str(uuid4())

    async def fake_snapshot(*, user_id=None, request_id=None):
        return {
            "request_id": request_id_value,
            "subject_user_id": user_id,
            "requested_by_user_id": user_id,
            "request_status": "executing",
            "subject_state": "tombstoned",
            "event_count": 7,
            "events": [
                {"event_type": "execution_started", "event_metadata": {}},
                {"event_type": "refresh_tokens_revoked", "event_metadata": {}},
                {"event_type": "provider_auth_disabled", "event_metadata": {}},
                {"event_type": "provider_auth_verified", "event_metadata": {}},
                {"event_type": "verification_completed", "event_metadata": {}},
                {"event_type": "execution_completed", "event_metadata": {}},
                {
                    "event_type": "request_status_synchronized",
                    "event_metadata": {
                        "request_status": "completed",
                        "reason": "self_service_execution_completed",
                    },
                },
            ],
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

    projection = (
        await account_deletion_service.build_account_deletion_lifecycle_projection(
            user_id=user_id,
        )
    )
    response = AccountDeletionLifecycleProjection.model_validate(projection)

    assert projection["status"] == "completed"
    assert projection["request_status"] == "executing"
    assert projection["request_status_drift"] is True
    assert response.status == "completed"
    assert response.request_status == "executing"
    assert response.request_status_drift is True
    assert projection["execution_completed"] is True
    assert projection["verification_completed"] is True


async def test_lifecycle_projection_exposes_request_status_drift(monkeypatch):
    user_id = str(uuid4())
    request_id_value = str(uuid4())
    stopped_at = datetime(2026, 6, 23, 10, 9, tzinfo=timezone.utc)

    async def fake_snapshot(*, user_id=None, request_id=None):
        return {
            "request_id": request_id_value,
            "subject_user_id": user_id,
            "requested_by_user_id": user_id,
            "request_status": "executing",
            "subject_state": "tombstoned",
            "event_count": 3,
            "events": [
                {
                    "event_type": "provider_auth_verification_failed",
                    "event_metadata": {"reason": "provider_auth_verification_failed"},
                    "created_at": stopped_at,
                },
                {
                    "event_type": "execution_failed",
                    "event_metadata": {"reason": "provider_auth_disable_failed"},
                    "created_at": stopped_at,
                },
            ],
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

    projection = (
        await account_deletion_service.build_account_deletion_lifecycle_projection(
            user_id=user_id,
        )
    )

    assert projection["status"] == "recovery_required"
    assert projection["request_status_drift"] is True
    assert projection["failure_reasons"] == [
        "provider_auth_disable_failed",
        "provider_auth_verification_failed",
    ]
    assert projection["stopped_at"] == stopped_at


async def test_lifecycle_projection_treats_non_active_without_request_as_recovery_required(
    monkeypatch,
):
    user_id = str(uuid4())

    async def fake_snapshot(*, user_id=None, request_id=None):
        return {
            "request_id": None,
            "subject_user_id": user_id,
            "requested_by_user_id": None,
            "request_status": None,
            "subject_state": "deletion_requested",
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

    projection = (
        await account_deletion_service.build_account_deletion_lifecycle_projection(
            user_id=user_id,
        )
    )

    assert projection["status"] == "recovery_required"
    assert projection["request_status"] is None


def test_stuck_execution_query_excludes_terminal_event_completed_requests():
    source = inspect.getsource(
        account_deletion_repo.list_stuck_account_deletion_requests
    )

    assert "r.request_status = 'executing'" in source
    assert "'execution_completed'::app.account_deletion_event_type" in source
    assert "'operator_recovery_completed'::app.account_deletion_event_type" in source
    assert "not exists" in source.lower()
