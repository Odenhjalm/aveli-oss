from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from app.services import account_deletion_service

pytestmark = pytest.mark.anyio("asyncio")

ROOT = Path(__file__).resolve().parents[2]


def _base_inputs(**overrides):
    return {
        "subject_user_id": str(uuid4()),
        "billing_projection_available": True,
        "membership_id": None,
        "membership_status": None,
        "membership_source": None,
        "membership_expires_at": None,
        "membership_provider": None,
        "membership_provider_customer_id": None,
        "membership_provider_subscription_id": None,
        "latest_order_stripe_subscription_id": None,
        "latest_order_stripe_customer_id": None,
        "stripe_customer_id": None,
        "order_count": 0,
        "payment_count": 0,
        "billing_log_count": 0,
        "has_trial_evidence": False,
        "has_cancellation_evidence": False,
        "billing_resolution_status": None,
        "billing_resolution_provider": None,
        "billing_resolution_id": None,
        "retained_billing_evidence_confirmed": False,
        **overrides,
    }


async def _project(monkeypatch, inputs):
    async def fake_read_billing_projection_inputs(user_id):
        assert str(user_id)
        return inputs

    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "read_billing_projection_inputs",
        fake_read_billing_projection_inputs,
    )
    return await account_deletion_service.build_account_deletion_billing_projection(
        user_id=inputs["subject_user_id"],
        now=datetime(2026, 5, 20, tzinfo=timezone.utc),
    )


async def test_no_billing_relationship_returns_no_required_resolution(monkeypatch):
    projection = await _project(monkeypatch, _base_inputs())

    assert projection["classification"] == "none"
    assert projection["requires_billing_resolution"] is False
    assert projection["future_billing_risk"] is False


async def test_active_stripe_membership_requires_billing_resolution(monkeypatch):
    projection = await _project(
        monkeypatch,
        _base_inputs(
            membership_id=str(uuid4()),
            membership_status="active",
            membership_source="purchase",
            membership_provider_subscription_id="sub_active",
            membership_provider_customer_id="cus_active",
            order_count=1,
            payment_count=1,
        ),
    )

    assert projection["classification"] == "stripe_active_requires_resolution"
    assert projection["requires_billing_resolution"] is True
    assert projection["future_billing_risk"] is True
    assert projection["provider_subscription_id"] == "sub_active"


async def test_active_stripe_membership_with_resolution_row_still_requires_resolution(
    monkeypatch,
):
    projection = await _project(
        monkeypatch,
        _base_inputs(
            billing_resolution_id=str(uuid4()),
            billing_resolution_provider="stripe",
            billing_resolution_status="resolution_required",
            membership_id=str(uuid4()),
            membership_status="active",
            membership_source="purchase",
            membership_provider="stripe",
            membership_provider_subscription_id="sub_active",
            membership_provider_customer_id="cus_active",
            order_count=1,
            payment_count=1,
        ),
    )

    assert projection["classification"] == "stripe_active_requires_resolution"
    assert projection["requires_billing_resolution"] is True
    assert projection["future_billing_risk"] is True


async def test_trialing_evidence_requires_billing_resolution(monkeypatch):
    projection = await _project(
        monkeypatch,
        _base_inputs(
            membership_id=str(uuid4()),
            membership_status="active",
            membership_source="purchase",
            membership_provider_subscription_id="sub_trial",
            has_trial_evidence=True,
            billing_log_count=1,
        ),
    )

    assert projection["classification"] == "stripe_trialing_requires_resolution"
    assert projection["requires_billing_resolution"] is True


async def test_canceled_current_period_is_not_deletion_blocker(monkeypatch):
    projection = await _project(
        monkeypatch,
        _base_inputs(
            membership_id=str(uuid4()),
            membership_status="canceled",
            membership_source="purchase",
            membership_expires_at=datetime(2026, 6, 1, tzinfo=timezone.utc),
            membership_provider_subscription_id="sub_canceled",
            has_cancellation_evidence=True,
            order_count=1,
        ),
    )

    assert projection["classification"] == "stripe_canceled_no_future_billing_risk"
    assert projection["requires_billing_resolution"] is False
    assert projection["retained_billing_evidence_present"] is True


@pytest.mark.parametrize(
    "resolution_status",
    ["resolution_required", "resolution_pending"],
)
async def test_stale_pending_resolution_does_not_override_canceled_active_membership(
    monkeypatch,
    resolution_status,
):
    projection = await _project(
        monkeypatch,
        _base_inputs(
            billing_resolution_id=str(uuid4()),
            billing_resolution_provider="stripe",
            billing_resolution_status=resolution_status,
            billing_resolution_provider_subscription_id="sub_stale_resolution",
            membership_id=str(uuid4()),
            membership_status="canceled",
            membership_source="purchase",
            membership_expires_at=datetime(2026, 6, 1, tzinfo=timezone.utc),
            membership_provider="stripe",
            membership_provider_subscription_id="sub_canceled_current",
            membership_provider_customer_id="cus_canceled_current",
            has_cancellation_evidence=True,
            order_count=1,
            payment_count=1,
            billing_log_count=1,
        ),
    )

    assert projection["classification"] == "stripe_canceled_no_future_billing_risk"
    assert projection["requires_billing_resolution"] is False
    assert projection["future_billing_risk"] is False
    assert projection["retained_billing_evidence_present"] is True
    assert projection["provider_subscription_id"] == "sub_canceled_current"
    assert projection["provider_customer_id"] == "cus_canceled_current"


async def test_canceled_active_purchase_without_safe_provider_identity_blocks(monkeypatch):
    projection = await _project(
        monkeypatch,
        _base_inputs(
            membership_id=str(uuid4()),
            membership_status="canceled",
            membership_source="purchase",
            membership_expires_at=datetime(2026, 6, 1, tzinfo=timezone.utc),
            order_count=1,
            payment_count=1,
        ),
    )

    assert projection["classification"] == "stale_provider_mapping_recovery_required"
    assert projection["requires_billing_resolution"] is True
    assert projection["recovery_required"] is True


async def test_expired_membership_with_retained_evidence_is_not_blocker(monkeypatch):
    projection = await _project(
        monkeypatch,
        _base_inputs(
            membership_id=str(uuid4()),
            membership_status="expired",
            membership_source="purchase",
            membership_expires_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            order_count=2,
            payment_count=2,
            billing_log_count=3,
        ),
    )

    assert projection["classification"] == "expired_no_billing_risk"
    assert projection["requires_billing_resolution"] is False
    assert projection["retained_billing_evidence_present"] is True


@pytest.mark.parametrize("status", ["past_due", "unpaid"])
async def test_past_due_or_unpaid_maps_to_non_blocking_retention_notice(
    monkeypatch,
    status,
):
    projection = await _project(
        monkeypatch,
        _base_inputs(
            membership_id=str(uuid4()),
            membership_status=status,
            membership_source="purchase",
            membership_provider_subscription_id=f"sub_{status}",
            order_count=1,
        ),
    )

    assert projection["classification"] == "stripe_past_due_or_unpaid_retention_notice"
    assert projection["requires_billing_resolution"] is False
    assert projection["future_billing_risk"] is False
    assert projection["retained_billing_evidence_present"] is True
    assert projection["archival_unblock_allowed"] is True


async def test_stale_past_due_resolution_row_no_longer_blocks_deletion(monkeypatch):
    projection = await _project(
        monkeypatch,
        _base_inputs(
            billing_resolution_id=str(uuid4()),
            billing_resolution_provider="stripe",
            billing_resolution_status="resolution_required",
            membership_id=str(uuid4()),
            membership_status="past_due",
            membership_source="purchase",
            membership_provider_subscription_id="sub_past_due",
            order_count=1,
        ),
    )

    assert projection["classification"] == "stripe_past_due_or_unpaid_retention_notice"
    assert projection["requires_billing_resolution"] is False
    assert projection["future_billing_risk"] is False


async def test_missing_provider_mapping_for_active_purchase_requires_recovery(monkeypatch):
    projection = await _project(
        monkeypatch,
        _base_inputs(
            membership_id=str(uuid4()),
            membership_status="active",
            membership_source="purchase",
            order_count=1,
            payment_count=1,
            stripe_customer_id="cus_without_subscription",
        ),
    )

    assert projection["classification"] == "stale_provider_mapping_recovery_required"
    assert projection["recovery_required"] is True
    assert projection["requires_billing_resolution"] is True


async def test_storekit_resolution_row_maps_to_guidance_not_backend_cancel(monkeypatch):
    projection = await _project(
        monkeypatch,
        _base_inputs(
            billing_resolution_id=str(uuid4()),
            billing_resolution_provider="apple_iap",
            billing_resolution_status="storekit_guidance_required",
            retained_billing_evidence_confirmed=True,
        ),
    )

    assert projection["classification"] == "storekit_guidance_required"
    assert projection["storekit_guidance_required"] is True
    assert projection["provider"] == "apple_iap"
    assert projection["future_billing_risk"] is False


async def test_retained_billing_evidence_alone_is_not_blocker(monkeypatch):
    projection = await _project(
        monkeypatch,
        _base_inputs(order_count=1, payment_count=1, billing_log_count=1),
    )

    assert projection["classification"] == "retained_evidence_only"
    assert projection["retained_billing_evidence_present"] is True
    assert projection["requires_billing_resolution"] is False


@pytest.mark.parametrize(
    ("resolution_status", "expected_lifecycle"),
    [
        ("resolution_required", "billing_pending"),
        ("resolution_pending", "billing_pending"),
        ("failed_retryable", "failed_retryable"),
        ("recovery_required", "recovery_required"),
        ("blocked_terminal", "blocked_terminal"),
    ],
)
async def test_lifecycle_projection_maps_billing_evidence(
    monkeypatch,
    resolution_status,
    expected_lifecycle,
):
    user_id = str(uuid4())

    async def fake_lifecycle_snapshot(*, user_id=None, request_id=None):
        return {
            "subject_user_id": user_id,
            "request_id": None,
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

    async def fail_billing_projection(*args, **kwargs):
        raise AssertionError(
            f"billing status {resolution_status} must not own lifecycle truth"
        )

    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "fetch_account_deletion_lifecycle_snapshot",
        fake_lifecycle_snapshot,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "read_billing_projection_inputs",
        fail_billing_projection,
    )

    projection = await account_deletion_service.build_account_deletion_lifecycle_projection(
        user_id=user_id
    )

    assert expected_lifecycle
    assert projection["status"] == "not_requested"
    assert "billing_resolution_status" not in projection
    assert "billing_resolution_id" not in projection


async def test_access_disabled_lifecycle_evidence_overrides_billing_pending(monkeypatch):
    user_id = str(uuid4())

    async def fake_lifecycle_snapshot(*, user_id=None, request_id=None):
        return {
            "subject_user_id": user_id,
            "request_id": str(uuid4()),
            "requested_by_user_id": user_id,
            "requested_at": None,
            "request_status": "executing",
            "subject_state": "tombstoned",
            "event_count": 4,
            "events": [
                {"event_type": "provider_auth_verified", "event_metadata": {}},
                {"event_type": "verification_completed", "event_metadata": {}},
                {"event_type": "execution_completed", "event_metadata": {}},
            ],
            "active_refresh_tokens": 0,
            "active_user_devices": 0,
            "pending_notification_deliveries": 0,
            "pending_push_device_deliveries": 0,
        }

    async def fail_billing_projection(*args, **kwargs):
        raise AssertionError("billing state must not override completed lifecycle evidence")

    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "fetch_account_deletion_lifecycle_snapshot",
        fake_lifecycle_snapshot,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "read_billing_projection_inputs",
        fail_billing_projection,
    )

    projection = await account_deletion_service.build_account_deletion_lifecycle_projection(
        user_id=user_id
    )

    assert projection["status"] == "completed"


def test_slot_0068_models_idempotency_without_provider_mutation():
    source = (
        ROOT
        / "backend"
        / "supabase"
        / "baseline_v2_slots"
        / "V2_0068_account_deletion_billing_resolution.sql"
    ).read_text(encoding="utf-8")

    assert "account_deletion_billing_resolutions_idempotency_key_idx" in source
    assert "request_provider_subscription_idx" in source
    assert "request_provider_customer_idx" in source
    assert "stripe.Subscription.modify" not in source
    assert "stripe.Subscription.cancel" not in source
    assert "stripe.Refund.create" not in source


def test_account_deletion_code_has_no_provider_or_media_mutation_path():
    sources = "\n".join(
        (
            ROOT / path
        ).read_text(encoding="utf-8")
        for path in (
            "backend/app/routes/account_deletion.py",
            "backend/app/services/account_deletion_service.py",
            "backend/app/repositories/account_deletion.py",
        )
    )
    forbidden = (
        "stripe.Subscription.modify",
        "stripe.Subscription.cancel",
        "stripe.Refund.create",
        "supabase_auth.delete_user",
        "delete from storage.objects",
    )
    for marker in forbidden:
        assert marker not in sources

    import inspect

    from app.services import account_deletion_service

    helper_source = inspect.getsource(
        account_deletion_service._stop_stripe_renewal_for_deletion
    )
    assert helper_source.count("cancel_subscription_intent(") == 1
    service_source = (
        ROOT / "backend/app/services/account_deletion_service.py"
    ).read_text(encoding="utf-8")
    assert service_source.count("cancel_subscription_intent(") == 1
    for path in (
        "backend/app/routes/account_deletion.py",
        "backend/app/repositories/account_deletion.py",
    ):
        assert "cancel_subscription_intent(" not in (ROOT / path).read_text(
            encoding="utf-8"
        )
