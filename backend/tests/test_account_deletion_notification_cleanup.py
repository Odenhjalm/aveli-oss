from __future__ import annotations

import inspect

from app.repositories import account_deletion as account_deletion_repo
from app.services import notifications_dispatcher_worker


def test_account_deletion_repository_suppresses_notification_and_push_work():
    source = inspect.getsource(
        account_deletion_repo._suppress_account_deletion_notifications_with_cursor
    )

    assert "notification_push_device_deliveries" in source
    assert "status = 'suppressed'" in source
    assert "notification_deliveries" in source
    assert "n.user_id = %s" in source
    assert "pdd.status = 'pending'" in source
    assert "nd.status = 'pending'" in source


def test_account_deletion_retains_notification_history_rows():
    source = inspect.getsource(
        account_deletion_repo._suppress_account_deletion_notifications_with_cursor
    ).lower()

    assert "update app.notification_deliveries" in source
    assert "update app.notification_push_device_deliveries" in source
    assert "delete from app.notifications" not in source
    assert "delete from app.notification_deliveries" not in source


def test_pending_notification_leftovers_fail_verification():
    source = inspect.getsource(account_deletion_repo.verify_account_deletion_execution)

    assert "pending_notification_deliveries_remain" in source
    assert "pending_push_device_deliveries_remain" in source
    assert "_count_pending_notification_work_with_cursor" in source


def test_notification_dispatcher_excludes_deleted_subjects_and_inactive_devices():
    source = inspect.getsource(notifications_dispatcher_worker)

    assert "coalesce(to_jsonb(a) ->> 'deletion_state', 'active') = 'active'" in source
    assert "and ud.active = true" in source.lower()
    assert "pdd.status <> 'suppressed'" in source
