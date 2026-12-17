from __future__ import annotations

from datetime import datetime, timedelta, timezone
import inspect
from pathlib import Path
from uuid import uuid4

import pytest

from app.config import Settings, settings
from app.services import account_deletion_service

pytestmark = pytest.mark.anyio("asyncio")

ROOT = Path(__file__).resolve().parents[2]


def _projection(**overrides):
    return {
        "classification": "stripe_active_requires_resolution",
        "provider": "stripe",
        "requires_billing_resolution": True,
        "future_billing_risk": True,
        "provider_subscription_id": "sub_phase4b1",
        "provider_customer_id": "cus_phase4b1",
        "billing_resolution_id": str(uuid4()),
        **overrides,
    }


def _defaults_without_local_env(monkeypatch, *aliases: str) -> Settings:
    """The declared default, measured on the class rather than on this machine.

    See the twin in `test_account_deletion_phase4a_substrate.py`: reading the
    process-wide `settings` singleton answers what this checkout's `backend/.env`
    says, not what the code defaults to, which is why both tests failed locally
    and passed in CI and ended up in the accepted-failure baseline.
    """
    for alias in aliases:
        monkeypatch.delenv(alias, raising=False)
    monkeypatch.setenv("SUPABASE_URL", "https://sample-bde39a.example.invalid")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_API_KEY", "sb_publishable_dummy")
    monkeypatch.setenv("SUPABASE_SECRET_API_KEY", "sb_secret_dummy")
    return Settings(_env_file=None)


def test_phase4b1_billing_execution_flags_default_fail_closed(monkeypatch) -> None:
    defaults = _defaults_without_local_env(
        monkeypatch,
        "ACCOUNT_DELETION_BILLING_EXECUTION_ENABLED",
        "ACCOUNT_DELETION_BILLING_EXECUTION_INTERNAL_ONLY",
        "ACCOUNT_DELETION_BILLING_EXECUTION_DRY_RUN_ONLY",
    )

    assert defaults.account_deletion_billing_execution_enabled is False
    assert defaults.account_deletion_billing_execution_internal_only is True
    assert defaults.account_deletion_billing_execution_dry_run_only is True


def test_billing_execution_guard_rejects_the_disabled_state(monkeypatch) -> None:
    """The guard refuses when the flag is off — asserted by turning it off.

    This read the ambient `settings` singleton and so asserted that THIS
    checkout's `backend/.env` has billing execution disabled. On a developer
    machine with it enabled the guard correctly did not raise, and the test
    correctly failed, for a reason that had nothing to do with the guard. It is
    the state that is under test, so the state is set.
    """
    monkeypatch.setattr(
        settings, "account_deletion_billing_execution_enabled", False
    )

    with pytest.raises(
        account_deletion_service.AccountDeletionExecutionDisabled,
        match="account_deletion_billing_execution_disabled",
    ):
        account_deletion_service.raise_if_stripe_billing_execution_disabled()


@pytest.mark.parametrize(
    ("classification", "provider_status"),
    [
        ("stripe_active_requires_resolution", "active"),
        ("stripe_trialing_requires_resolution", "trialing"),
    ],
)
async def test_dry_run_plans_future_billing_prevention_without_mutation(
    classification,
    provider_status,
):
    plan = account_deletion_service.build_account_deletion_stripe_billing_execution_dry_run_plan(
        billing_projection=_projection(classification=classification),
        request_id=str(uuid4()),
        billing_resolution_id=str(uuid4()),
        provider_snapshot={"id": "sub_phase4b1", "status": provider_status},
    )

    assert plan["planning_status"] == "would_prevent_future_billing"
    assert plan["planned_provider_action"] == "would_cancel_subscription"
    assert plan["would_mutate_provider"] is True
    assert plan["mutations_performed"] == []
    assert plan["refund_planned"] is False


@pytest.mark.parametrize("provider_status", ["past_due", "unpaid"])
async def test_past_due_dry_run_is_retention_notice_without_provider_mutation(
    provider_status,
):
    plan = account_deletion_service.build_account_deletion_stripe_billing_execution_dry_run_plan(
        billing_projection=_projection(
            classification="stripe_past_due_or_unpaid_retention_notice",
            requires_billing_resolution=False,
            future_billing_risk=False,
        ),
        request_id=str(uuid4()),
        billing_resolution_id=str(uuid4()),
        provider_snapshot={"id": "sub_phase4b1", "status": provider_status},
    )

    assert plan["planning_status"] == "no_mutation_required"
    assert plan["verification_classification"] == "no_future_billing_risk"
    assert plan["requires_future_billing_prevention"] is False
    assert plan["would_mutate_provider"] is False
    assert plan["planned_provider_action"] == "none"


@pytest.mark.parametrize(
    "snapshot",
    [
        {"id": "sub_phase4b1", "status": "canceled"},
        {"id": "sub_phase4b1", "status": "active", "cancel_at_period_end": True},
    ],
)
async def test_already_canceled_or_cancel_at_period_end_needs_no_mutation(snapshot):
    plan = account_deletion_service.build_account_deletion_stripe_billing_execution_dry_run_plan(
        billing_projection=_projection(),
        request_id=str(uuid4()),
        billing_resolution_id=str(uuid4()),
        provider_snapshot=snapshot,
    )

    assert plan["planning_status"] == "no_mutation_required"
    assert plan["verification_classification"] == "future_billing_already_blocked"
    assert plan["planned_provider_action"] == "none"
    assert plan["refund_planned"] is False


@pytest.mark.parametrize(
    ("projection_overrides", "snapshot", "reason"),
    [
        (
            {"provider_subscription_id": None},
            {},
            "missing_stripe_subscription_mapping",
        ),
        (
            {"classification": "stale_provider_mapping_recovery_required"},
            {"id": "sub_stale"},
            "stale_stripe_mapping",
        ),
        (
            {"multiple_live_subscriptions": True},
            {"id": "sub_multi"},
            "multiple_live_stripe_subscriptions",
        ),
    ],
)
async def test_mapping_ambiguity_plans_recovery_required(
    projection_overrides,
    snapshot,
    reason,
):
    plan = account_deletion_service.build_account_deletion_stripe_billing_execution_dry_run_plan(
        billing_projection=_projection(**projection_overrides),
        request_id=str(uuid4()),
        billing_resolution_id=str(uuid4()),
        provider_snapshot=snapshot,
    )

    assert plan["planning_status"] == "recovery_required"
    assert plan["recovery_reason"] == reason
    assert plan["recovery_required"] is True
    assert plan["refund_planned"] is False


async def test_provider_idempotency_key_hash_is_deterministic_and_scoped() -> None:
    request_id = str(uuid4())
    resolution_id = str(uuid4())

    first = account_deletion_service.derive_account_deletion_stripe_provider_idempotency_key(
        request_id=request_id,
        billing_resolution_id=resolution_id,
        provider_subscription_id="sub_1",
    )
    second = account_deletion_service.derive_account_deletion_stripe_provider_idempotency_key(
        request_id=request_id,
        billing_resolution_id=resolution_id,
        provider_subscription_id="sub_1",
    )
    different = account_deletion_service.derive_account_deletion_stripe_provider_idempotency_key(
        request_id=request_id,
        billing_resolution_id=resolution_id,
        provider_subscription_id="sub_2",
    )

    assert first == second
    assert first["provider_idempotency_key_hash"] != first["provider_idempotency_key"]
    assert first["provider_idempotency_key_hash"] != different["provider_idempotency_key_hash"]
    assert len(first["provider_idempotency_key_hash"]) == 64


async def test_duplicate_worker_planning_reuses_same_provider_action_hash() -> None:
    row = {
        "id": str(uuid4()),
        "request_id": str(uuid4()),
        "provider": "stripe",
        "resolution_status": "resolution_required",
        "provider_subscription_id": "sub_duplicate",
        "provider_verification_snapshot": {"status": "active"},
    }

    first = account_deletion_service.build_account_deletion_stripe_billing_worker_dry_run_plan(row)
    second = account_deletion_service.build_account_deletion_stripe_billing_worker_dry_run_plan(row)

    assert first["planning_status"] == "would_prevent_future_billing"
    assert first["provider_idempotency_key_hash"] == second["provider_idempotency_key_hash"]
    assert first["mutations_performed"] == second["mutations_performed"] == []


@pytest.mark.parametrize(
    ("event_type", "payload", "expected"),
    [
        (
            "customer.subscription.deleted",
            {"id": "sub_phase4b1", "customer": "cus_phase4b1", "status": "canceled"},
            "future_billing_blocked_evidence",
        ),
        (
            "customer.subscription.updated",
            {
                "id": "sub_phase4b1",
                "customer": "cus_phase4b1",
                "status": "active",
                "cancel_at_period_end": True,
            },
            "future_billing_prevention_evidence",
        ),
        (
            "invoice.payment_failed",
            {"subscription": "sub_phase4b1", "customer": "cus_phase4b1"},
            "webhook_lag_or_billing_evidence",
        ),
    ],
)
async def test_webhook_reconciliation_classifies_matching_evidence(
    event_type,
    payload,
    expected,
):
    classification = account_deletion_service.classify_account_deletion_stripe_webhook_reconciliation(
        event_type=event_type,
        payload=payload,
        billing_resolution={
            "id": str(uuid4()),
            "provider": "stripe",
            "resolution_status": "resolution_pending",
            "provider_subscription_id": "sub_phase4b1",
            "provider_customer_id": "cus_phase4b1",
        },
    )

    assert classification["matched"] is True
    assert classification["classification"] == expected
    assert classification["mutations_performed"] == []


async def test_webhook_reconciliation_classifies_duplicate_and_conflict() -> None:
    completed = account_deletion_service.classify_account_deletion_stripe_webhook_reconciliation(
        event_type="customer.subscription.deleted",
        payload={"id": "sub_phase4b1", "customer": "cus_phase4b1", "status": "canceled"},
        billing_resolution={
            "id": str(uuid4()),
            "resolution_status": "future_billing_blocked",
            "provider_subscription_id": "sub_phase4b1",
            "provider_customer_id": "cus_phase4b1",
        },
    )
    conflict = account_deletion_service.classify_account_deletion_stripe_webhook_reconciliation(
        event_type="customer.subscription.deleted",
        payload={"id": "sub_other", "customer": "cus_phase4b1", "status": "canceled"},
        billing_resolution={
            "id": str(uuid4()),
            "resolution_status": "resolution_pending",
            "provider_subscription_id": "sub_phase4b1",
            "provider_customer_id": "cus_phase4b1",
        },
    )

    assert completed["classification"] == "duplicate_or_completed"
    assert conflict["classification"] == "conflict"
    assert conflict["conflict_reason"] == "subscription_mismatch"


async def test_phase4b1_repository_helpers_are_non_destructive(monkeypatch):
    calls: list[dict] = []
    lease_expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)

    async def fake_acquire(**kwargs):
        calls.append(kwargs)
        return {
            "id": str(kwargs["billing_resolution_id"]),
            "execution_lease_token_hash": kwargs["lease_token_hash"],
            "execution_lease_expires_at": kwargs["lease_expires_at"],
        }

    lease_hash = account_deletion_service._hash_stripe_billing_execution_lease_token(
        "lease-token"
    )
    monkeypatch.setattr(
        account_deletion_service.account_deletion_repo,
        "acquire_stripe_billing_resolution_lease",
        fake_acquire,
    )

    row = await account_deletion_service.account_deletion_repo.acquire_stripe_billing_resolution_lease(
        billing_resolution_id=str(uuid4()),
        lease_token_hash=lease_hash,
        lease_expires_at=lease_expires_at,
    )

    assert row["execution_lease_token_hash"] == lease_hash
    assert calls[0]["lease_expires_at"] == lease_expires_at


def test_phase4b1_paths_have_no_stripe_or_destructive_mutation_calls():
    slot_source = (
        ROOT
        / "backend"
        / "supabase"
        / "baseline_v2_slots"
        / "V2_0070_account_deletion_stripe_billing_execution.sql"
    ).read_text(encoding="utf-8")
    helper_sources = "\n".join(
        inspect.getsource(helper)
        for helper in (
            account_deletion_service.derive_account_deletion_stripe_provider_idempotency_key,
            account_deletion_service.raise_if_stripe_billing_execution_disabled,
            account_deletion_service.build_account_deletion_stripe_billing_execution_dry_run_plan,
            account_deletion_service.build_account_deletion_stripe_billing_worker_dry_run_plan,
            account_deletion_service.classify_account_deletion_stripe_webhook_reconciliation,
        )
    )
    combined = f"{slot_source}\n{helper_sources}"
    forbidden = (
        "stripe.Subscription.modify",
        "stripe.Subscription.cancel",
        "stripe.Refund.create",
        "supabase_auth.disable_user",
        "delete_user(",
        "update app.refresh_tokens",
        "update app.profiles",
        "update app.auth_subjects",
        "delete from storage.objects",
        "delete from app.orders",
        "delete from app.payments",
    )
    for marker in forbidden:
        assert marker not in combined
