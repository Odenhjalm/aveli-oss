from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from app.services import membership_grant_service, referral_service

pytestmark = pytest.mark.anyio("asyncio")


async def test_redeem_referral_routes_membership_grant_through_canonical_service(monkeypatch):
    effective_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    expires_at = datetime(2026, 2, 1, tzinfo=timezone.utc)

    redeem_mock = AsyncMock(
        return_value={
            "id": "ref_1",
            "code": "REFCODE1",
            "teacher_id": "teacher_1",
            "effective_at": effective_at,
            "expires_at": expires_at,
        }
    )
    grant_mock = AsyncMock(return_value={"membership_id": "membership_1"})

    monkeypatch.setattr(referral_service.referrals_repo, "redeem_referral_code", redeem_mock)
    monkeypatch.setattr(
        referral_service.membership_grant_service,
        "grant_non_purchase_membership",
        grant_mock,
    )

    await referral_service.redeem_referral(
        code="REFCODE1",
        user_id="user_1",
        email="user@example.com",
    )

    # A failed mock call comparison would print the code, even on a regression.
    assert redeem_mock.await_count == 1
    redemption = redeem_mock.await_args.kwargs
    redemption_matches = (
        redemption["code"] == "REFCODE1"
        and redemption["user_id"] == "user_1"
        and redemption["email"] == "user@example.com"
    )
    assert redemption_matches
    assert grant_mock.await_count == 1
    grant = grant_mock.await_args.kwargs
    audit = grant["audit_info"]
    audit_is_minimal = (
        set(audit) == {"referral_id", "teacher_id"}
        and audit["referral_id"] == "ref_1"
        and audit["teacher_id"] == "teacher_1"
    )
    assert audit_is_minimal
    assert grant["user_id"] == "user_1"
    assert grant["source"] == "referral"
    assert grant["effective_at"] == effective_at
    assert grant["expires_at"] == expires_at
    assert grant["audit_step"] == "referral_membership_grant_applied"


@pytest.mark.parametrize("already_applied", [False, True])
async def test_grant_non_purchase_membership_writes_once_and_logs_once(monkeypatch, already_applied):
    """Perform one membership write and one log write per delivery."""
    effective_at = datetime(2026, 3, 1, tzinfo=timezone.utc)
    expires_at = datetime(2026, 4, 1, tzinfo=timezone.utc)
    membership_row = {
        "membership_id": "membership_1",
        "user_id": "user_1",
        "status": "active",
        "effective_at": effective_at,
        "expires_at": expires_at,
        "canceled_at": None,
        "ended_at": None,
        "source": "referral",
        "created_at": effective_at,
        "updated_at": effective_at,
    }

    # Share the in-memory transaction connection across the service boundary.
    connection = object()

    @asynccontextmanager
    async def grant_transaction(_user_id):
        yield connection

    monkeypatch.setattr(
        membership_grant_service.membership_support_repo,
        "membership_grant_transaction", grant_transaction,
    )
    duplicate_check = AsyncMock(return_value=already_applied)
    monkeypatch.setattr(
        membership_grant_service.membership_support_repo,
        "has_membership_grant", duplicate_check,
    )
    monkeypatch.setattr(membership_grant_service, "_utc_now", lambda: effective_at)

    upsert_mock = AsyncMock(return_value=membership_row)
    log_mock = AsyncMock()
    sync_mock = AsyncMock()
    # Read the membership before applying the gift.
    get_membership_mock = AsyncMock(return_value=membership_row if already_applied else None)

    monkeypatch.setattr(
        membership_grant_service.memberships_repo,
        "get_membership",
        get_membership_mock,
    )
    monkeypatch.setattr(
        membership_grant_service.memberships_repo,
        "upsert_membership_record",
        upsert_mock,
    )
    monkeypatch.setattr(
        membership_grant_service.membership_support_repo,
        "insert_billing_log",
        log_mock,
    )
    monkeypatch.setattr(membership_grant_service, "sync_onboarding_state", sync_mock)

    result = await membership_grant_service.grant_non_purchase_membership(
        user_id="user_1",
        source="referral",
        effective_at=effective_at,
        expires_at=expires_at,
        audit_step="referral_membership_grant_applied",
        audit_info={"referral_id": "ref_1"},
    )

    assert result == membership_row
    duplicate_check.assert_awaited_once_with(
        user_id="user_1", source="referral", identity={"referral_id": "ref_1"}, conn=connection,
    )
    sync_mock.assert_awaited_once_with("user_1")
    if already_applied:
        upsert_mock.assert_not_awaited()
        log_mock.assert_not_awaited()
        return
    upsert_mock.assert_awaited_once_with(
        "user_1",
        status="active",
        effective_at=effective_at,
        expires_at=expires_at,
        canceled_at=None,
        ended_at=None,
        source="referral",
        conn=connection,
    )
    log_mock.assert_awaited_once()
    info = log_mock.await_args.kwargs["info"]
    assert info["referral_id"] == "ref_1"
    assert info["source"] == "referral"
    assert info["membership_id"] == "membership_1"


async def test_referral_membership_grant_requires_expires_at() -> None:
    with pytest.raises(ValueError, match="referral membership grants require expires_at"):
        await membership_grant_service.grant_non_purchase_membership(
            user_id="user_1",
            source="referral",
            effective_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
            expires_at=None,
            audit_step="referral_membership_grant_applied",
        )


def test_referral_link_does_not_target_register_parameter() -> None:
    link = referral_service.build_signup_url("REFCODE1")

    targets_profile = link.endswith("/create-profile?referral_code=REFCODE1")
    targets_login = "/login" in link
    assert targets_profile
    assert not targets_login
