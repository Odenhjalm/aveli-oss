from __future__ import annotations

from datetime import datetime, timezone
import inspect
import re
from uuid import uuid4

import pytest

from app.config import settings
from app.repositories import account_deletion as account_deletion_repo
from app.services import account_deletion_service

pytestmark = pytest.mark.anyio("asyncio")


def _base_dry_run(user_id: str, *, dependency_blocking: bool = False) -> dict:
    dependencies = []
    stop_conditions = []
    if dependency_blocking:
        dependencies.append(
            {
                "surface": "app.memberships",
                "classification": "LEGALLY_AUDIT_PRESERVED",
                "row_count": 1,
                "blocking": True,
                "note": "membership authority requires commerce handling",
            }
        )
        stop_conditions.append("dependency_requires_governed_handling:app.memberships")

    dry_run = {
        "dry_run_generated_at": datetime.now(timezone.utc),
        "target": {
            "user_id": user_id,
            "auth_user_exists": True,
            "auth_subject_exists": True,
            "profile_exists": True,
            "auth_email": "self@example.test",
            "subject_email": "self@example.test",
            "display_name": "Self Service",
            "role": "learner",
            "onboarding_state": "completed",
            "subject_deletion_state": "active",
            "profile_deletion_state": "active",
        },
        "dependencies": dependencies,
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
        "billing_projection": {
            "classification": "none",
            "provider": None,
            "requires_billing_resolution": False,
            "future_billing_risk": False,
            "retained_billing_evidence_present": False,
            "recovery_required": False,
            "blocked_terminal": False,
            "failed_retryable": False,
            "storekit_guidance_required": False,
            "provider_subscription_id": None,
            "provider_customer_id": None,
            "membership_status": None,
            "membership_source": None,
            "membership_expires_at": None,
            "order_count": 0,
            "payment_count": 0,
            "billing_log_count": 0,
            "archival_unblock_allowed": True,
            "provider_mutation_planned": False,
            "dry_run_only": True,
        },
        "readiness": {
            "safe_to_open_deletion_request": not dependency_blocking,
            "safe_to_execute_deletion": not dependency_blocking,
            "execution_enabled": True,
            "execution_blockers": [],
            "stop_conditions": stop_conditions,
        },
        "mutation_policy": {
            "mutation_mode": "dry_run_only",
            "mutations_performed": [],
            "deletes_performed": False,
            "anonymization_performed": False,
            "token_revocation_performed": False,
            "storage_removal_performed": False,
        },
        "actor_user_id": user_id,
    }
    dry_run["dry_run_digest"] = (
        account_deletion_service.compute_account_deletion_dry_run_digest(dry_run)
    )
    return dry_run


def _verification(provider_auth_disabled: bool | None = True) -> dict:
    return {
        "subject_tombstoned": True,
        "profile_anonymized": True,
        "active_refresh_tokens": 0,
        "active_user_devices": 0,
        "pending_notification_deliveries": 0,
        "pending_push_device_deliveries": 0,
        "profile_media_placements": 0,
        "media_assets_preserved": True,
        "storage_references_preserved": True,
        "auth_events_preserved": True,
        "media_pipeline_events_preserved": True,
        "provider_auth_disabled": provider_auth_disabled,
        "provider_auth_verified": provider_auth_disabled,
        "verified": True,
        "failures": [],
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
            "deleted": [{"target_hash": f"profile-{media_id}"}],
            "remaining": [],
        },
    }


def _failed_cleanup_report(media_id: str) -> dict:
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
            "remaining": [{"target_hash": f"remaining-{media_id}"}],
        },
    }


def _allow_self_service_pilot(monkeypatch, user_id: str) -> None:
    monkeypatch.setattr(
        settings,
        "account_deletion_self_service_pilot_subject_allowlist",
        user_id,
    )


async def test_self_service_preflight_uses_authenticated_subject_only(monkeypatch):
    user_id = str(uuid4())
    calls: list[tuple[str, str]] = []

    async def fake_dry_run(*, user_id, actor_user_id):
        calls.append((str(user_id), str(actor_user_id)))
        return _base_dry_run(str(user_id))

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", False)
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )

    result = await account_deletion_service.build_self_service_deletion_preflight(
        {"id": user_id}
    )

    assert calls == [(user_id, user_id)]
    assert result["status"] == "eligible"
    assert result["can_execute"] is False
    assert result["execution_blockers"] == [
        "account_deletion_self_service_executor_disabled"
    ]
    assert result["blockers"] == []
    assert result["hard_blockers"] == []


async def test_self_service_preflight_reports_commerce_blockers(monkeypatch):
    user_id = str(uuid4())

    async def fake_dry_run(*, user_id, actor_user_id):
        assert str(user_id) == str(actor_user_id)
        return _base_dry_run(str(user_id), dependency_blocking=True)

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    _allow_self_service_pilot(monkeypatch, user_id)
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )

    result = await account_deletion_service.build_self_service_deletion_preflight(
        {"id": user_id}
    )

    assert result["status"] == "blocked"
    assert result["can_execute"] is False
    assert result["blockers"][0]["surface"] == "app.memberships"
    assert result["blockers"][0]["authority"] == "commerce_membership_contract"


async def test_self_service_preflight_routes_active_stripe_membership_to_relinquish_flow(
    monkeypatch,
):
    user_id = str(uuid4())
    dry_run = _base_dry_run(user_id)
    dry_run["billing_projection"] = {
        **dry_run["billing_projection"],
        "classification": "stripe_active_requires_resolution",
        "provider": "stripe",
        "provider_subscription_id": "sub_active_current",
        "requires_billing_resolution": True,
        "future_billing_risk": True,
        "membership_status": "active",
        "membership_source": "purchase",
        "membership_expires_at": None,
        "order_count": 1,
    }
    dry_run["dry_run_digest"] = (
        account_deletion_service.compute_account_deletion_dry_run_digest(dry_run)
    )

    async def fake_dry_run(*, user_id, actor_user_id):
        assert str(user_id) == str(actor_user_id)
        return dry_run

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    _allow_self_service_pilot(monkeypatch, user_id)
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )

    result = await account_deletion_service.build_self_service_deletion_preflight(
        {"id": user_id}
    )

    assert result["status"] == "eligible"
    assert result["can_execute"] is True
    assert result["hard_blockers"] == []
    assert result["requires_premium_access_relinquish_acknowledgement"] is True
    assert result["temporary_blockers"][0]["code"] == (
        "premium_access_relinquish_acknowledgement_required"
    )
    assert result["temporary_blockers"][0]["message"] == (
        "Din prenumeration avslutas hos betalleverantören som en del av raderingen. "
        "Du debiteras inte igen, redan betald tid återbetalas inte och åtkomsten "
        "upphör direkt när kontot raderas."
    )
    assert all(item.get("action") != "cancel_membership" for item in result["temporary_blockers"])


async def test_self_service_preflight_blocks_active_purchase_without_subscription_reference(
    monkeypatch,
):
    user_id = str(uuid4())
    dry_run = _base_dry_run(user_id)
    dry_run["billing_projection"] = {
        **dry_run["billing_projection"],
        "classification": "stale_provider_mapping_recovery_required",
        "requires_billing_resolution": True,
        "recovery_required": True,
        "membership_status": "active",
        "membership_source": "purchase",
        "membership_expires_at": None,
        "order_count": 1,
    }
    dry_run["dry_run_digest"] = (
        account_deletion_service.compute_account_deletion_dry_run_digest(dry_run)
    )

    async def fake_dry_run(*, user_id, actor_user_id):
        return dry_run

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    _allow_self_service_pilot(monkeypatch, user_id)
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )

    result = await account_deletion_service.build_self_service_deletion_preflight(
        {"id": user_id}
    )

    assert result["status"] == "blocked"
    assert result["can_execute"] is False
    assert result["blockers"] == result["hard_blockers"]
    assert result["hard_blockers"][0]["message"] == (
        "Vi kan inte koppla medlemskapet till en betalning på egen hand. Kontakta "
        "support så löser vi det innan kontot raderas."
    )


async def test_self_service_preflight_treats_past_due_as_non_blocking_notice(
    monkeypatch,
):
    user_id = str(uuid4())
    dry_run = _base_dry_run(user_id)
    dry_run["billing_projection"] = {
        **dry_run["billing_projection"],
        "classification": "stripe_past_due_or_unpaid_retention_notice",
        "requires_billing_resolution": False,
        "future_billing_risk": False,
        "membership_status": "past_due",
        "membership_source": "purchase",
        "membership_expires_at": None,
        "retained_billing_evidence_present": True,
        "order_count": 1,
    }
    dry_run["dry_run_digest"] = (
        account_deletion_service.compute_account_deletion_dry_run_digest(dry_run)
    )

    async def fake_dry_run(*, user_id, actor_user_id):
        assert str(user_id) == str(actor_user_id)
        return dry_run

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    _allow_self_service_pilot(monkeypatch, user_id)
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )

    result = await account_deletion_service.build_self_service_deletion_preflight(
        {"id": user_id}
    )

    assert result["status"] == "eligible"
    assert result["can_execute"] is True
    assert result["blockers"] == []
    assert result["hard_blockers"] == []
    assert result["requires_premium_access_relinquish_acknowledgement"] is False
    assert any(
        notice["message"]
        == (
            "Det finns en tidigare obetald debitering kopplad till medlemskapet. "
            "Kontot kan fortfarande raderas."
        )
        for notice in result["archival_notices"]
    )


async def test_self_service_preflight_canceled_active_requires_relinquish_ack(
    monkeypatch,
):
    user_id = str(uuid4())
    dry_run = _base_dry_run(user_id)
    dry_run["billing_projection"] = {
        **dry_run["billing_projection"],
        "classification": "stripe_canceled_no_future_billing_risk",
        "membership_status": "canceled",
        "membership_source": "purchase",
        "membership_expires_at": datetime(2999, 6, 1, tzinfo=timezone.utc),
        "retained_billing_evidence_present": True,
        "order_count": 1,
    }
    dry_run["dry_run_digest"] = (
        account_deletion_service.compute_account_deletion_dry_run_digest(dry_run)
    )

    async def fake_dry_run(*, user_id, actor_user_id):
        assert str(user_id) == str(actor_user_id)
        return dry_run

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    _allow_self_service_pilot(monkeypatch, user_id)
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )

    result = await account_deletion_service.build_self_service_deletion_preflight(
        {"id": user_id}
    )

    assert result["status"] == "eligible"
    assert result["can_execute"] is True
    assert result["blockers"] == []
    assert result["hard_blockers"] == []
    assert result["requires_premium_access_relinquish_acknowledgement"] is True
    assert result["temporary_blockers"][0]["code"] == (
        "premium_access_relinquish_acknowledgement_required"
    )
    assert result["temporary_blockers"][0]["message"] == (
        "Medlemskapet är avslutat men åtkomsten gäller fortfarande. "
        "Du kan avstå resterande åtkomst nu."
    )
    assert result["archival_notices"][0]["message"] == (
        "Kvitton och betalningshistorik sparas enligt lag och blockerar inte raderingen."
    )


@pytest.mark.parametrize(
    "resolution_status",
    ["resolution_required", "resolution_pending"],
)
async def test_self_service_preflight_uses_relinquish_flow_for_canceled_active_with_stale_resolution(
    monkeypatch,
    resolution_status,
):
    user_id = str(uuid4())
    dry_run = _base_dry_run(user_id)
    dry_run["billing_projection"] = {
        **dry_run["billing_projection"],
        "classification": "stripe_canceled_no_future_billing_risk",
        "requires_billing_resolution": False,
        "future_billing_risk": False,
        "billing_resolution_status": resolution_status,
        "billing_resolution_id": str(uuid4()),
        "membership_status": "canceled",
        "membership_source": "purchase",
        "membership_expires_at": datetime(2999, 6, 1, tzinfo=timezone.utc),
        "provider_subscription_id": "sub_canceled_current",
        "provider_customer_id": "cus_canceled_current",
        "retained_billing_evidence_present": True,
        "order_count": 1,
    }
    dry_run["dry_run_digest"] = (
        account_deletion_service.compute_account_deletion_dry_run_digest(dry_run)
    )

    async def fake_dry_run(*, user_id, actor_user_id):
        assert str(user_id) == str(actor_user_id)
        return dry_run

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    _allow_self_service_pilot(monkeypatch, user_id)
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )

    result = await account_deletion_service.build_self_service_deletion_preflight(
        {"id": user_id}
    )

    assert result["status"] == "eligible"
    assert result["can_execute"] is True
    assert result["blockers"] == []
    assert result["hard_blockers"] == []
    assert result["requires_premium_access_relinquish_acknowledgement"] is True
    assert result["temporary_blockers"][0]["code"] == (
        "premium_access_relinquish_acknowledgement_required"
    )


async def test_self_service_preflight_requires_internal_pilot_allowlist(
    monkeypatch,
):
    user_id = str(uuid4())

    async def fake_dry_run(*, user_id, actor_user_id):
        assert str(user_id) == str(actor_user_id)
        return _base_dry_run(str(user_id))

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    monkeypatch.setattr(
        settings,
        "account_deletion_self_service_pilot_subject_allowlist",
        "",
    )
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )

    result = await account_deletion_service.build_self_service_deletion_preflight(
        {"id": user_id}
    )

    assert result["status"] == "eligible"
    assert result["can_execute"] is False
    assert result["execution_enabled"] is True
    assert result["execution_blockers"] == [
        "account_deletion_self_service_pilot_allowlist_empty"
    ]


async def test_self_service_preflight_allows_explicit_internal_pilot_subject(
    monkeypatch,
):
    user_id = str(uuid4())

    async def fake_dry_run(*, user_id, actor_user_id):
        assert str(user_id) == str(actor_user_id)
        return _base_dry_run(str(user_id))

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    _allow_self_service_pilot(monkeypatch, user_id)
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )

    result = await account_deletion_service.build_self_service_deletion_preflight(
        {"id": user_id}
    )

    assert result["status"] == "eligible"
    assert result["can_execute"] is True
    assert result["execution_blockers"] == []


async def test_self_service_execute_rejects_stale_digest_before_mutation(monkeypatch):
    user_id = str(uuid4())
    original = _base_dry_run(user_id)
    changed = _base_dry_run(user_id)
    changed["dependencies"].append(
        {
            "surface": "app.notification_preferences",
            "classification": "RETENTION_OR_CLEANUP_REQUIRED",
            "row_count": 1,
            "blocking": True,
            "note": "notification preferences require governed handling",
        }
    )
    changed["readiness"]["safe_to_open_deletion_request"] = False
    changed["readiness"]["safe_to_execute_deletion"] = False
    changed["readiness"]["stop_conditions"] = [
        "dependency_requires_governed_handling:app.notification_preferences"
    ]
    changed["dry_run_digest"] = (
        account_deletion_service.compute_account_deletion_dry_run_digest(changed)
    )
    assert changed["dry_run_digest"] != original["dry_run_digest"]

    async def fake_dry_run(*, user_id, actor_user_id):
        assert str(user_id) == str(actor_user_id)
        return changed

    async def fail_mutations(**kwargs):
        raise AssertionError("stale digest must not enter mutation path")

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    _allow_self_service_pilot(monkeypatch, user_id)
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "execute_account_deletion_app_mutations",
        fail_mutations,
    )

    with pytest.raises(account_deletion_service.AccountDeletionExecutionBlocked) as exc:
        await account_deletion_service.execute_self_service_deletion_saga(
            {"id": user_id, "deletion_state": "active"},
            preflight_digest=original["dry_run_digest"],
            premium_access_relinquish_acknowledged=True,
        )

    assert exc.value.code == "preflight_digest_mismatch"
    assert exc.value.details["expected_digest"] == changed["dry_run_digest"]


async def test_self_service_execute_blocks_when_executor_flag_disabled(
    async_client,
    monkeypatch,
):
    async def fake_resolver(token):
        return {"id": str(uuid4()), "email": "self@example.test", "role": "learner"}

    async def fail_execute(*args, **kwargs):
        raise account_deletion_service.AccountDeletionExecutionDisabled(
            "account_deletion_self_service_executor_disabled"
        )

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", False)
    monkeypatch.setattr(
        account_deletion_service,
        "resolve_self_service_deletion_actor_for_replay",
        fake_resolver,
    )
    monkeypatch.setattr(
        account_deletion_service,
        "execute_or_replay_self_service_deletion_saga",
        fail_execute,
    )
    response = await async_client.post(
        "/account/deletion/execute",
        json={
            "preflight_digest": "a" * 64,
            "premium_access_relinquish_acknowledged": True,
        },
        headers={"Authorization": "Bearer replay-token"},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "account_deletion_self_service_executor_disabled"


async def test_self_service_execute_service_reports_self_service_disabled_code(
    monkeypatch,
):
    user_id = str(uuid4())
    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", False)
    _allow_self_service_pilot(monkeypatch, user_id)

    with pytest.raises(
        account_deletion_service.AccountDeletionExecutionDisabled
    ) as exc_info:
        await account_deletion_service.execute_self_service_deletion_saga(
            {"id": user_id},
            preflight_digest="a" * 64,
            premium_access_relinquish_acknowledged=True,
        )

    assert exc_info.value.code == "account_deletion_self_service_executor_disabled"


async def test_self_service_execute_does_not_require_relinquish_ack_when_preflight_does_not(
    monkeypatch,
):
    user_id = str(uuid4())
    calls: list[str] = []

    async def fake_projection(*args, **kwargs):
        calls.append("projection")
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

    async def fake_saga(*args, **kwargs):
        calls.append("saga")
        assert kwargs["premium_access_relinquish_acknowledged"] is False
        return {"status": "completed"}

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    _allow_self_service_pilot(monkeypatch, user_id)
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
        preflight_digest="a" * 64,
        premium_access_relinquish_acknowledged=False,
    )

    assert result["status"] == "completed"
    assert calls == ["projection", "saga"]


@pytest.mark.parametrize(
    "execute_body",
    [
        {"preflight_digest": "a" * 64},
        {
            "preflight_digest": "a" * 64,
            "premium_access_relinquish_acknowledged": False,
        },
    ],
)
async def test_self_service_execute_route_accepts_missing_premium_relinquish_ack_by_default(
    async_client,
    monkeypatch,
    execute_body,
):
    user_id = str(uuid4())
    calls: list[bool] = []

    async def fake_resolver(token):
        return {"id": user_id, "email": "self@example.test", "role": "learner"}

    async def fake_execute(
        current,
        *,
        preflight_digest,
        premium_access_relinquish_acknowledged,
    ):
        calls.append(premium_access_relinquish_acknowledged)
        return {
            "status": "completed",
            "request_id": str(uuid4()),
            "target_user_id": user_id,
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
            "verification": _verification(),
        }

    monkeypatch.setattr(
        account_deletion_service,
        "resolve_self_service_deletion_actor_for_replay",
        fake_resolver,
    )
    monkeypatch.setattr(
        account_deletion_service,
        "execute_or_replay_self_service_deletion_saga",
        fake_execute,
    )

    response = await async_client.post(
        "/account/deletion/execute",
        json=execute_body,
        headers={"Authorization": "Bearer replay-token"},
    )

    assert response.status_code == 200
    assert calls == [False]


def test_premium_relinquish_acknowledgement_audit_metadata_covers_access_sources():
    metadata = account_deletion_repo._premium_access_relinquish_acknowledgement_metadata(
        True
    )

    assert metadata == {
        "acknowledged": True,
        "scope": [
            "purchase_backed_memberships",
            "grants",
            "coupon_memberships",
            "gifted_or_manual_premium_access",
        ],
    }


async def test_self_service_execute_requires_ack_for_canceled_active_membership(
    monkeypatch,
):
    user_id = str(uuid4())
    dry_run = _base_dry_run(user_id)
    dry_run["billing_projection"] = {
        **dry_run["billing_projection"],
        "classification": "stripe_canceled_no_future_billing_risk",
        "membership_status": "canceled",
        "membership_source": "purchase",
        "membership_expires_at": datetime(2999, 6, 1, tzinfo=timezone.utc),
        "retained_billing_evidence_present": True,
        "order_count": 1,
    }
    dry_run["dry_run_digest"] = (
        account_deletion_service.compute_account_deletion_dry_run_digest(dry_run)
    )

    async def fake_dry_run(*, user_id, actor_user_id):
        assert str(user_id) == str(actor_user_id)
        return dry_run

    async def fail_mutations(**kwargs):
        raise AssertionError("missing relinquish ack must not mutate")

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    _allow_self_service_pilot(monkeypatch, user_id)
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "execute_account_deletion_app_mutations",
        fail_mutations,
    )

    with pytest.raises(account_deletion_service.AccountDeletionExecutionBlocked) as exc:
        await account_deletion_service.execute_self_service_deletion_saga(
            {"id": user_id, "deletion_state": "active"},
            preflight_digest=dry_run["dry_run_digest"],
            premium_access_relinquish_acknowledged=False,
        )

    assert exc.value.code == "premium_access_relinquish_acknowledgement_required"


async def test_self_service_execute_allows_past_due_without_ack_and_closes_access(
    monkeypatch,
):
    user_id = str(uuid4())
    request_id = str(uuid4())
    membership_id = str(uuid4())
    dry_run = _base_dry_run(user_id)
    dry_run["billing_projection"] = {
        **dry_run["billing_projection"],
        "classification": "stripe_past_due_or_unpaid_retention_notice",
        "membership_status": "past_due",
        "membership_source": "purchase",
        "membership_expires_at": None,
        "retained_billing_evidence_present": True,
        "order_count": 1,
        "payment_count": 1,
        "billing_log_count": 1,
    }
    dry_run["dry_run_digest"] = (
        account_deletion_service.compute_account_deletion_dry_run_digest(dry_run)
    )
    mutation_kwargs: dict = {}
    verify_kwargs: dict = {}
    appended_events: list[str] = []

    async def fake_dry_run(*, user_id, actor_user_id):
        assert str(user_id) == str(actor_user_id)
        return dry_run

    async def fake_mutations(**kwargs):
        mutation_kwargs.update(kwargs)
        return {
            "request_id": request_id,
            "lifecycle_events": [
                "execution_started",
                "membership_access_closed_for_deletion",
                "refresh_tokens_revoked",
                "profile_anonymized",
                "app_subject_tombstoned",
            ],
            "mutations_performed": [
                "membership_past_due_access_closed",
                "refresh_tokens_revoked",
                "profile_anonymized",
                "auth_subject_tombstoned",
            ],
            "target_media_asset_ids": [],
            "detached_media_asset_ids": [],
            "target_media_asset_count_before": 0,
            "media_pipeline_event_count_before": 0,
            "auth_events_subject_count_before": 0,
            "auth_events_actor_count_before": 0,
            "commerce_retention_counts_before": {
                "orders": 1,
                "payments": 1,
                "billing_logs_by_user": 1,
                "billing_logs_by_order": 0,
                "stripe_customers": 1,
            },
            "premium_access_relinquished_memberships": [],
            "past_due_memberships_closed_for_deletion": [
                {
                    "membership_id": membership_id,
                    "source": "purchase",
                    "provider": "stripe",
                    "has_provider_customer_id": True,
                    "has_provider_subscription_id": True,
                    "previous_status": "past_due",
                }
            ],
            "membership_access_closed_memberships": [
                {
                    "membership_id": membership_id,
                    "source": "purchase",
                    "provider": "stripe",
                    "has_provider_customer_id": True,
                    "has_provider_subscription_id": True,
                    "previous_status": "past_due",
                }
            ],
        }

    async def fake_append_event(**kwargs):
        appended_events.append(kwargs["event_type"])
        return str(uuid4())

    async def fake_disable_user(disabled_user_id: str, **kwargs):
        assert disabled_user_id == user_id
        return {"id": disabled_user_id}

    async def fake_verify_disabled(disabled_user_id: str):
        assert disabled_user_id == user_id
        return {"verified": True, "banned_until": "2999-01-01T00:00:00+00:00"}

    async def fake_verify(**kwargs):
        verify_kwargs.update(kwargs)
        return _verification(provider_auth_disabled=True)

    async def fake_status_sync(**kwargs):
        assert kwargs["request_status"] == "completed"

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    _allow_self_service_pilot(monkeypatch, user_id)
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
        fake_append_event,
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
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "synchronize_account_deletion_request_status",
        fake_status_sync,
    )

    result = await account_deletion_service.execute_self_service_deletion_saga(
        {"id": user_id, "deletion_state": "active"},
        preflight_digest=dry_run["dry_run_digest"],
        premium_access_relinquish_acknowledged=False,
    )

    assert result["status"] == "completed"
    assert mutation_kwargs["premium_access_relinquish_acknowledged"] is False
    assert verify_kwargs["expected_premium_relinquished_membership_count"] == 0
    assert verify_kwargs["expected_membership_access_closed_count"] == 1
    assert "provider_auth_disabled" in appended_events


def test_app_mutation_source_closes_past_due_without_losing_provider_refs():
    source = inspect.getsource(
        account_deletion_repo.execute_account_deletion_app_mutations
    )

    assert "status = 'past_due'::app.membership_status" in source
    assert 'event_type="billing_resolution_completed"' in source
    assert '"membership_access_closed_for_deletion": True' in source
    assert "provider_customer_id is not null as has_provider_customer_id" in source
    assert (
        "provider_subscription_id is not null as has_provider_subscription_id"
        in source
    )


def test_app_mutation_audit_events_use_supported_account_deletion_enum_labels():
    source = inspect.getsource(
        account_deletion_repo.execute_account_deletion_app_mutations
    )
    supported_event_types = {
        "app_subject_tombstoned",
        "billing_resolution_completed",
        "device_invalidation_completed",
        "execution_started",
        "notification_delivery_suppressed",
        "notifications_suppressed",
        "profile_anonymized",
        "profile_media_detached",
        "refresh_tokens_revoked",
    }

    direct_event_types = set(re.findall(r'event_type="([^"]+)"', source))

    assert direct_event_types <= supported_event_types
    assert "premium_access_relinquished" in source
    assert 'event_type="premium_access_relinquished"' not in source
    assert 'event_type="membership_access_closed_for_deletion"' not in source
    assert 'event_type="notification_preferences_disabled"' not in source
    assert '"premium_access_relinquished": True' in source
    assert '"relinquish_reason": "canceled_active_until_expiry"' in source
    assert '"remaining_access_revoked": True' in source


def test_account_deletion_media_dependency_taxonomy_keeps_profile_media_executable():
    source = inspect.getsource(account_deletion_repo)

    assert "purpose <> 'profile_media'::app.media_purpose" in source
    assert "ma.owner_user_id is not null" in source
    assert "ma.owner_user_id <> s.owner_user_id" in source
    assert "ma.owner_user_id is distinct from s.owner_user_id" not in source
    assert "'upload_session'::text as proof_source" in source
    assert "'profile_avatar'::text as proof_source" in source
    assert "'profile_media_placement'::text as proof_source" in source


async def test_self_service_execute_requires_pilot_allowlist_with_feature_flag(
    monkeypatch,
):
    user_id = str(uuid4())
    saga_calls: list[str] = []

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

    async def fake_saga(*args, **kwargs):
        saga_calls.append("called")
        return {"status": "completed"}

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    monkeypatch.setattr(
        settings,
        "account_deletion_self_service_pilot_subject_allowlist",
        "",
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

    with pytest.raises(account_deletion_service.AccountDeletionExecutionBlocked) as exc:
        await account_deletion_service.execute_or_replay_self_service_deletion_saga(
            {"id": user_id, "deletion_state": "active"},
            preflight_digest="a" * 64,
            premium_access_relinquish_acknowledged=True,
        )

    assert exc.value.code == "account_deletion_self_service_pilot_allowlist_empty"
    assert saga_calls == []


async def test_self_service_execute_blocks_non_allowlisted_subject_before_mutation(
    monkeypatch,
):
    user_id = str(uuid4())
    other_user_id = str(uuid4())
    dry_run = _base_dry_run(user_id)
    calls: list[str] = []

    async def fake_dry_run(*args, **kwargs):
        calls.append("dry_run")
        return dry_run

    async def fail_mutations(**kwargs):
        calls.append("mutations")
        raise AssertionError("pilot gate must prevent app mutations")

    async def fail_append(**kwargs):
        calls.append("event")
        raise AssertionError("pilot gate must not append execution events")

    async def fail_disable(*args, **kwargs):
        calls.append("provider")
        raise AssertionError("pilot gate must not mutate provider auth")

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    _allow_self_service_pilot(monkeypatch, other_user_id)
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "execute_account_deletion_app_mutations",
        fail_mutations,
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "append_account_deletion_event",
        fail_append,
    )
    monkeypatch.setattr(
        account_deletion_service.supabase_auth,
        "disable_user",
        fail_disable,
    )

    with pytest.raises(account_deletion_service.AccountDeletionExecutionBlocked) as exc:
        await account_deletion_service.execute_self_service_deletion_saga(
            {"id": user_id, "deletion_state": "active"},
            preflight_digest=dry_run["dry_run_digest"],
            premium_access_relinquish_acknowledged=True,
        )

    assert exc.value.code == "account_deletion_self_service_pilot_subject_not_allowlisted"
    assert calls == []


async def test_self_service_execute_blocks_wildcard_pilot_allowlist(monkeypatch):
    user_id = str(uuid4())
    dry_run = _base_dry_run(user_id)
    calls: list[str] = []

    async def fake_dry_run(*args, **kwargs):
        calls.append("dry_run")
        return dry_run

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    monkeypatch.setattr(
        settings,
        "account_deletion_self_service_pilot_subject_allowlist",
        "*",
    )
    monkeypatch.setattr(
        account_deletion_service,
        "build_account_deletion_dry_run",
        fake_dry_run,
    )

    with pytest.raises(account_deletion_service.AccountDeletionExecutionBlocked) as exc:
        await account_deletion_service.execute_self_service_deletion_saga(
            {"id": user_id, "deletion_state": "active"},
            preflight_digest=dry_run["dry_run_digest"],
            premium_access_relinquish_acknowledged=True,
        )

    assert exc.value.code == "account_deletion_self_service_pilot_allowlist_invalid"
    assert calls == []


async def test_self_service_execute_returns_backend_routing_authority(
    async_client,
    monkeypatch,
):
    user_id = str(uuid4())
    request_id = str(uuid4())

    async def fake_resolver(token):
        assert token == "replay-token"
        return {"id": user_id, "email": "self@example.test", "role": "learner"}

    async def fake_execute(
        current,
        *,
        preflight_digest,
        premium_access_relinquish_acknowledged,
    ):
        assert current["id"] == user_id
        assert preflight_digest == "a" * 64
        assert premium_access_relinquish_acknowledged is True
        return {
            "status": "completed",
            "request_id": request_id,
            "target_user_id": user_id,
            "preflight_digest": preflight_digest,
            "clear_auth": True,
            "route": "landing",
            "replay": False,
            "lifecycle_status": "completed",
            "request_status": "completed",
            "request_status_drift": False,
            "subject_state": "tombstoned",
            "failure_reasons": [],
            "lifecycle_events": ["execution_started", "execution_completed"],
            "mutations_performed": ["refresh_tokens_revoked"],
            "deletes_performed": False,
            "storage_removal_performed": False,
            "media_lifecycle_cleanup_requested": False,
            "provider_auth_action": "disabled",
            "verification": _verification(),
        }

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    monkeypatch.setattr(
        account_deletion_service,
        "resolve_self_service_deletion_actor_for_replay",
        fake_resolver,
    )
    monkeypatch.setattr(
        account_deletion_service,
        "execute_or_replay_self_service_deletion_saga",
        fake_execute,
    )
    response = await async_client.post(
        "/account/deletion/execute",
        json={
            "preflight_digest": "a" * 64,
            "premium_access_relinquish_acknowledged": True,
        },
        headers={"Authorization": "Bearer replay-token"},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "completed"
    assert payload["clear_auth"] is True
    assert payload["route"] == "landing"
    assert payload["target_user_id"] == user_id


async def test_self_service_saga_skips_media_cleanup_when_no_personal_media(
    monkeypatch,
):
    user_id = str(uuid4())
    request_id = str(uuid4())
    dry_run = _base_dry_run(user_id)
    appended_events: list[str] = []
    disabled_users: list[str] = []
    status_syncs: list[str] = []

    async def fake_dry_run(*, user_id, actor_user_id):
        assert str(user_id) == str(actor_user_id)
        return dry_run

    async def fake_mutations(**kwargs):
        return {
            "request_id": request_id,
            "lifecycle_events": ["execution_started", "refresh_tokens_revoked"],
            "mutations_performed": [
                "auth_subject_deletion_requested",
                "refresh_tokens_revoked",
                "auth_subject_tombstoned",
            ],
            "target_media_asset_ids": [],
            "detached_media_asset_ids": [],
            "target_media_asset_count_before": 0,
            "media_pipeline_event_count_before": 0,
            "auth_events_subject_count_before": 0,
            "auth_events_actor_count_before": 0,
        }

    async def fake_append_event(**kwargs):
        appended_events.append(kwargs["event_type"])
        return str(uuid4())

    async def fail_cleanup(**kwargs):
        raise AssertionError("no target personal media should skip cleanup")

    async def fake_disable_user(disabled_user_id: str, **kwargs):
        disabled_users.append(disabled_user_id)
        return {"id": disabled_user_id}

    async def fake_verify_disabled(disabled_user_id: str):
        assert disabled_user_id == user_id
        return {
            "verified": True,
            "provider_user_id": disabled_user_id,
            "banned_until": "2999-01-01T00:00:00+00:00",
            "app_metadata": {
                "disabled_by": "aveli_self_service_account_deletion",
                "disable_reason": "account_deletion_tombstone",
            },
        }

    async def fake_verify(**kwargs):
        return _verification(provider_auth_disabled=True)

    async def fake_status_sync(**kwargs):
        status_syncs.append(kwargs["request_status"])

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    _allow_self_service_pilot(monkeypatch, user_id)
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
        fake_append_event,
    )
    monkeypatch.setattr(
        account_deletion_service.media_cleanup,
        "request_lifecycle_evaluation",
        fail_cleanup,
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
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "synchronize_account_deletion_request_status",
        fake_status_sync,
    )

    result = await account_deletion_service.execute_self_service_deletion_saga(
        {"id": user_id},
        preflight_digest=dry_run["dry_run_digest"],
        premium_access_relinquish_acknowledged=True,
    )

    assert result["status"] == "completed"
    assert result["clear_auth"] is True
    assert result["route"] == "landing"
    assert result["media_lifecycle_cleanup_requested"] is False
    assert disabled_users == [user_id]
    assert status_syncs == ["completed"]
    assert appended_events == [
        "provider_auth_disabled",
        "provider_auth_verified",
        "verification_completed",
        "execution_completed",
    ]


async def test_self_service_saga_cleans_personal_profile_media_before_completion(
    monkeypatch,
):
    user_id = str(uuid4())
    request_id = str(uuid4())
    media_id = str(uuid4())
    dry_run = _base_dry_run(user_id)
    appended_events: list[str] = []
    cleanup_calls: list[dict] = []
    status_syncs: list[str] = []
    verify_kwargs: dict = {}

    async def fake_dry_run(*, user_id, actor_user_id):
        assert str(user_id) == str(actor_user_id)
        return dry_run

    async def fake_mutations(**kwargs):
        return {
            "request_id": request_id,
            "lifecycle_events": ["execution_started", "refresh_tokens_revoked"],
            "mutations_performed": [
                "auth_subject_deletion_requested",
                "refresh_tokens_revoked",
                "auth_subject_tombstoned",
            ],
            "target_media_asset_ids": [media_id],
            "target_media_asset_proofs": {
                media_id: ["profile_avatar", "upload_session"],
            },
            "detached_media_asset_ids": [media_id],
            "target_media_asset_count_before": 1,
            "media_pipeline_event_count_before": 2,
            "auth_events_subject_count_before": 0,
            "auth_events_actor_count_before": 0,
        }

    async def fake_append_event(**kwargs):
        appended_events.append(kwargs["event_type"])
        return str(uuid4())

    async def fake_cleanup(**kwargs):
        cleanup_calls.append(kwargs)
        return _successful_cleanup_report(media_id)

    async def fake_disable_user(disabled_user_id: str, **kwargs):
        assert disabled_user_id == user_id
        return {"id": disabled_user_id}

    async def fake_verify_disabled(disabled_user_id: str):
        assert disabled_user_id == user_id
        return {"verified": True, "banned_until": "2999-01-01T00:00:00+00:00"}

    async def fake_verify(**kwargs):
        verify_kwargs.update(kwargs)
        return _verification(provider_auth_disabled=True)

    async def fake_status_sync(**kwargs):
        status_syncs.append(kwargs["request_status"])

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    _allow_self_service_pilot(monkeypatch, user_id)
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
        fake_append_event,
    )
    monkeypatch.setattr(
        account_deletion_service.media_cleanup,
        "cleanup_account_deletion_personal_profile_media",
        fake_cleanup,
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
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "synchronize_account_deletion_request_status",
        fake_status_sync,
    )

    result = await account_deletion_service.execute_self_service_deletion_saga(
        {"id": user_id},
        preflight_digest=dry_run["dry_run_digest"],
        premium_access_relinquish_acknowledged=True,
    )

    assert result["status"] == "completed"
    assert result["media_lifecycle_cleanup_requested"] is True
    assert result["storage_removal_performed"] is True
    assert result["personal_media_cleanup"]["status"] == "completed"
    assert cleanup_calls == [
        {
            "subject_user_id": user_id,
            "media_asset_ids": [media_id],
            "ownership_proofs": {
                media_id: ["profile_avatar", "upload_session"],
            },
        }
    ]
    assert verify_kwargs["expected_media_asset_count"] == 0
    assert verify_kwargs["expected_media_pipeline_event_count"] == 2
    assert verify_kwargs["storage_reference_pairs"] == []
    assert status_syncs == ["completed"]
    assert appended_events == [
        "provider_auth_disabled",
        "provider_auth_verified",
        "media_lifecycle_cleanup_requested",
        "media_lifecycle_cleanup_requested",
        "verification_completed",
        "execution_completed",
    ]


async def test_self_service_saga_cleanup_failure_blocks_completion(monkeypatch):
    user_id = str(uuid4())
    request_id = str(uuid4())
    media_id = str(uuid4())
    dry_run = _base_dry_run(user_id)
    appended_events: list[str] = []
    status_syncs: list[str] = []

    async def fake_dry_run(*, user_id, actor_user_id):
        assert str(user_id) == str(actor_user_id)
        return dry_run

    async def fake_mutations(**kwargs):
        return {
            "request_id": request_id,
            "lifecycle_events": ["execution_started", "refresh_tokens_revoked"],
            "mutations_performed": [
                "auth_subject_deletion_requested",
                "refresh_tokens_revoked",
                "auth_subject_tombstoned",
            ],
            "target_media_asset_ids": [media_id],
            "target_media_asset_proofs": {
                media_id: ["profile_avatar"],
            },
            "detached_media_asset_ids": [media_id],
            "target_media_asset_count_before": 1,
            "media_pipeline_event_count_before": 0,
            "auth_events_subject_count_before": 0,
            "auth_events_actor_count_before": 0,
        }

    async def fake_append_event(**kwargs):
        appended_events.append(kwargs["event_type"])
        return str(uuid4())

    async def fake_cleanup(**kwargs):
        return _failed_cleanup_report(media_id)

    async def fake_disable_user(disabled_user_id: str, **kwargs):
        assert disabled_user_id == user_id
        return {"id": disabled_user_id}

    async def fake_verify_disabled(disabled_user_id: str):
        assert disabled_user_id == user_id
        return {"verified": True, "banned_until": "2999-01-01T00:00:00+00:00"}

    async def fail_verify(**kwargs):
        raise AssertionError("cleanup failure must block post-execution verification")

    async def fake_status_sync(**kwargs):
        status_syncs.append(kwargs["request_status"])

    monkeypatch.setattr(settings, "account_deletion_self_service_executor_enabled", True)
    _allow_self_service_pilot(monkeypatch, user_id)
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
        fake_append_event,
    )
    monkeypatch.setattr(
        account_deletion_service.media_cleanup,
        "cleanup_account_deletion_personal_profile_media",
        fake_cleanup,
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
        await account_deletion_service.execute_self_service_deletion_saga(
            {"id": user_id},
            preflight_digest=dry_run["dry_run_digest"],
            premium_access_relinquish_acknowledged=True,
        )

    assert appended_events == [
        "provider_auth_disabled",
        "provider_auth_verified",
        "media_lifecycle_cleanup_requested",
        "execution_failed",
    ]
    assert status_syncs == ["failed"]
    assert "verification_completed" not in appended_events
    assert "execution_completed" not in appended_events


async def test_storage_reference_verification_reads_a_present_none_as_not_preserved(
    monkeypatch,
) -> None:
    pair = ("profile-media", "object/that/is/already/gone")

    async def _fetch_details(pairs):
        assert list(pairs) == [pair]
        return {pair: None}, True

    monkeypatch.setattr(
        account_deletion_repo.storage_objects,
        "fetch_storage_object_details",
        _fetch_details,
    )

    assert await account_deletion_repo._storage_references_preserved([pair]) is False
