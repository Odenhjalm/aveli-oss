from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import re

import pytest


pytestmark = pytest.mark.anyio("asyncio")


def _current_user(*, onboarding_state: str = "completed") -> dict[str, object]:
    return {
        "id": "entry-user-1",
        "email": "entry@example.com",
        "onboarding_state": onboarding_state,
        "role": "learner",
    }


async def _get_entry_state(
    async_client,
    monkeypatch,
    *,
    current_user: dict[str, object],
    membership: dict[str, object] | None,
    latest_paid_payment: dict[str, object] | None = None,
    latest_cancel_intent: dict[str, object] | None = None,
    verified_cancel_subscription: dict[str, object] | None = None,
    headers: dict[str, str] | None = None,
    pending_invitation_count: int = 0,
    live_invitations: tuple = (),
    elected_tier: str | None = None,
):
    from app import auth
    from app.main import app
    from app.routes import entry_state

    async def _live_invitations(*, user_id: str):
        assert user_id == current_user["id"]
        return live_invitations

    monkeypatch.setattr(
        entry_state.audience_resolutions,
        "registered_lesson_invitations",
        _live_invitations,
    )

    async def _fake_read_election(user_id: str):
        assert user_id == current_user["id"]
        return elected_tier

    monkeypatch.setattr(entry_state.membership_tier_elections, "read_election", _fake_read_election)

    async def _fake_get_current_user() -> dict[str, object]:
        return current_user

    async def _fake_count_pending(*, user_id: str, email: str) -> int:
        assert user_id == current_user["id"]
        assert email == current_user["email"]
        return pending_invitation_count

    monkeypatch.setattr(
        entry_state.invitation_service.repository,
        "count_pending_for_user",
        _fake_count_pending,
    )

    async def _fake_get_membership(user_id: str, *, conn=None) -> dict[str, object] | None:
        assert user_id == current_user["id"]
        return membership

    async def _fake_list_user_orders(user_id: str, *, limit: int = 200):
        assert user_id == current_user["id"]
        assert limit == 200
        return []

    async def _fake_get_latest_paid_membership_payment(
        user_id: str,
        *,
        provider_subscription_id: str | None = None,
    ) -> dict[str, object] | None:
        assert user_id == current_user["id"]
        return latest_paid_payment

    async def _fake_get_latest_cancel_subscription_intent(
        user_id: str,
        *,
        provider_subscription_id: str | None,
    ) -> dict[str, object] | None:
        assert user_id == current_user["id"]
        assert provider_subscription_id is not None
        return latest_cancel_intent

    async def _fake_verify_stripe_subscription_cancel_at_period_end(
        provider_subscription_id: str,
    ) -> dict[str, object] | None:
        assert provider_subscription_id
        return verified_cancel_subscription

    app.dependency_overrides[auth.get_current_user] = _fake_get_current_user
    monkeypatch.setattr(
        entry_state.memberships_repo,
        "get_membership",
        _fake_get_membership,
    )
    monkeypatch.setattr(
        entry_state.orders_repo,
        "list_user_orders",
        _fake_list_user_orders,
    )
    monkeypatch.setattr(
        entry_state.payments_repo,
        "get_latest_paid_membership_payment",
        _fake_get_latest_paid_membership_payment,
    )
    monkeypatch.setattr(
        entry_state.membership_support_repo,
        "get_latest_cancel_subscription_intent",
        _fake_get_latest_cancel_subscription_intent,
    )
    monkeypatch.setattr(
        entry_state.subscription_service,
        "verify_stripe_subscription_cancel_at_period_end",
        _fake_verify_stripe_subscription_cancel_at_period_end,
    )
    try:
        return await async_client.get("/entry-state", headers=headers)
    finally:
        app.dependency_overrides.pop(auth.get_current_user, None)


def _without_membership(payload: dict[str, object]) -> dict[str, object]:
    assert isinstance(payload["needs_tier_election"], bool)
    from app.services.text_catalog_service import onboarding_recovery_texts
    assert payload["onboarding_ui"] == onboarding_recovery_texts()
    # DPP-C4-PRO-ENTRY-STATE-AMENDMENT-v1: exactly one typed tier field beside the row's
    # own facts. These unit tests mock the row read, so the consistent tier read cannot
    # complete and the field honestly says "unavailable"; the row-derived fields above
    # never depend on it. Real-database proofs of the tier live in tests/dpp_p03.
    assert payload["membership_tier"] in {None, "free_member", "member", "pro", "unavailable"}
    return {
        key: value for key, value in payload.items()
        if key not in {"membership", "needs_tier_election", "onboarding_ui", "membership_tier"}
    }


def _parse_response_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


async def test_entry_state_requires_authentication(async_client) -> None:
    response = await async_client.get("/entry-state")

    assert response.status_code == 401


async def test_entry_state_denies_incomplete_onboarding(async_client, monkeypatch):
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(onboarding_state="incomplete"),
        membership={"status": "active", "source": "purchase", "expires_at": None},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert _without_membership(payload) == {
        "can_enter_app": False,
        "onboarding_state": "incomplete",
        "onboarding_completed": False,
        "membership_active": True,
        "needs_onboarding": True,
        "needs_payment": False,
        "role": "learner",
        "pending_invitation_count": 0,
    }
    assert payload["membership"] == {
        "is_active": True,
        "lifecycle_state": "active",
        "future_billing_state": "unknown",
        "status": "active",
        "source": "purchase",
    }


async def test_live_invitation_exposes_only_lesson_home_before_app_entry(
    async_client, monkeypatch
):
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(onboarding_state="incomplete"),
        membership=None,
        live_invitations=({"gathering_id": "lesson"},),
    )
    assert response.status_code == 200
    assert response.json()["has_live_lesson_invitation"] is True
    assert response.json()["can_enter_app"] is False


async def test_entry_state_denies_welcome_pending_onboarding(
    async_client,
    monkeypatch,
):
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(onboarding_state="welcome_pending"),
        membership={"status": "active", "source": "purchase", "expires_at": None},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert _without_membership(payload) == {
        "can_enter_app": False,
        "onboarding_state": "welcome_pending",
        "onboarding_completed": False,
        "membership_active": True,
        "needs_onboarding": True,
        "needs_payment": False,
        "role": "learner",
        "pending_invitation_count": 0,
    }
    assert payload["membership"] == {
        "is_active": True,
        "lifecycle_state": "active",
        "future_billing_state": "unknown",
        "status": "active",
        "source": "purchase",
    }


async def test_entry_state_rejects_noncanonical_onboarding_state(
    async_client,
    monkeypatch,
):
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(onboarding_state="profile_created"),
        membership={"status": "active", "source": "purchase", "expires_at": None},
    )

    assert response.status_code == 500, response.text
    assert response.json()["detail"] == "internal_error"


@pytest.mark.parametrize(
    ("membership", "expected_needs_payment"),
    [
        (None, True),
        ({"status": "inactive", "source": "purchase", "expires_at": None}, True),
        ({"status": "unknown", "source": "purchase", "expires_at": None}, True),
    ],
)
async def test_entry_state_denies_missing_or_inactive_membership(
    async_client,
    monkeypatch,
    membership,
    expected_needs_payment: bool,
) -> None:
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(),
        membership=membership,
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert _without_membership(payload) == {
        "can_enter_app": False,
        "onboarding_state": "completed",
        "onboarding_completed": True,
        "membership_active": False,
        "needs_onboarding": False,
        "needs_payment": expected_needs_payment,
        "role": "learner",
        "pending_invitation_count": 0,
    }
    expected_lifecycle = "none"
    if membership is None:
        assert payload["membership"] == {
            "is_active": False,
            "lifecycle_state": expected_lifecycle,
            "future_billing_state": "none",
            "can_purchase": True,
        }
    else:
        assert payload["membership"] == {
            "is_active": False,
            "lifecycle_state": expected_lifecycle,
            "future_billing_state": "none",
            "status": membership["status"],
            "source": membership["source"],
            "can_purchase": True,
        }


async def test_free_learner_new_signup_entry_state_is_payment_satisfied(
    async_client,
    monkeypatch,
) -> None:
    from app.routes import entry_state

    monkeypatch.setattr(
        entry_state.settings,
        "aveli_release_posture",
        "free_learner",
    )
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(onboarding_state="incomplete"),
        membership=None,
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert _without_membership(payload) == {
        "can_enter_app": False,
        "onboarding_state": "incomplete",
        "onboarding_completed": False,
        "membership_active": True,
        "needs_onboarding": True,
        "needs_payment": False,
        "role": "learner",
        "pending_invitation_count": 0,
    }
    assert payload["membership"] == {
        "is_active": True,
        "lifecycle_state": "active",
        "future_billing_state": "none",
        "status": "active",
        "source": "free_learner_app_entry_access",
        "authority": "free_learner_app_entry_access",
    }


async def test_free_learner_completed_onboarding_can_enter_app(
    async_client,
    monkeypatch,
) -> None:
    from app.routes import entry_state

    monkeypatch.setattr(
        entry_state.settings,
        "aveli_release_posture",
        "free_learner",
    )
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(onboarding_state="completed"),
        membership=None,
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert _without_membership(payload) == {
        "can_enter_app": True,
        "onboarding_state": "completed",
        "onboarding_completed": True,
        "membership_active": True,
        "needs_onboarding": False,
        "needs_payment": False,
        "role": "learner",
        "pending_invitation_count": 0,
    }
    assert payload["membership"]["source"] == "free_learner_app_entry_access"
    assert payload["membership"]["authority"] == "free_learner_app_entry_access"


async def test_ordinary_paid_incomplete_user_still_needs_payment(
    async_client,
    monkeypatch,
) -> None:
    from app.routes import entry_state

    monkeypatch.setattr(entry_state.settings, "aveli_release_posture", "")
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(onboarding_state="incomplete"),
        membership=None,
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert _without_membership(payload) == {
        "can_enter_app": False,
        "onboarding_state": "incomplete",
        "onboarding_completed": False,
        "membership_active": False,
        "needs_onboarding": True,
        "needs_payment": True,
        "role": "learner",
        "pending_invitation_count": 0,
    }
    assert payload["membership"] == {
        "is_active": False,
        "lifecycle_state": "none",
        "future_billing_state": "none",
        "can_purchase": True,
    }


async def test_storekit_validation_incomplete_user_still_needs_payment(
    async_client,
    monkeypatch,
) -> None:
    from app.routes import entry_state

    monkeypatch.setattr(
        entry_state.settings,
        "aveli_release_posture",
        "storekit_membership_validation",
    )
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(onboarding_state="incomplete"),
        membership=None,
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert _without_membership(payload) == {
        "can_enter_app": False,
        "onboarding_state": "incomplete",
        "onboarding_completed": False,
        "membership_active": False,
        "needs_onboarding": True,
        "needs_payment": True,
        "role": "learner",
        "pending_invitation_count": 0,
    }


async def test_free_learner_app_entry_access_creates_no_payment_evidence(
    monkeypatch,
) -> None:
    from app.routes import entry_state

    async def _fake_get_membership(user_id: str, *, conn=None) -> None:
        assert user_id == _current_user()["id"]
        return None

    async def _fail_payment_evidence_call(*_: object, **__: object) -> None:
        raise AssertionError(
            "free learner entry-state must not inspect payment evidence"
        )

    monkeypatch.setattr(
        entry_state.settings,
        "aveli_release_posture",
        "free_learner",
    )
    monkeypatch.setattr(
        entry_state.memberships_repo,
        "get_membership",
        _fake_get_membership,
    )
    monkeypatch.setattr(
        entry_state.orders_repo,
        "list_user_orders",
        _fail_payment_evidence_call,
    )
    monkeypatch.setattr(
        entry_state.payments_repo,
        "get_latest_paid_membership_payment",
        _fail_payment_evidence_call,
    )
    monkeypatch.setattr(
        entry_state.membership_support_repo,
        "get_latest_cancel_subscription_intent",
        _fail_payment_evidence_call,
    )
    monkeypatch.setattr(
        entry_state.subscription_service,
        "verify_stripe_subscription_cancel_at_period_end",
        _fail_payment_evidence_call,
    )

    result = await entry_state.build_entry_state(
        _current_user(onboarding_state="incomplete")
    )

    assert result.membership_active is True
    assert result.needs_payment is False
    assert result.needs_onboarding is True
    assert result.can_enter_app is False
    assert result.membership == {
        "is_active": True,
        "lifecycle_state": "active",
        "future_billing_state": "none",
        "status": "active",
        "source": "free_learner_app_entry_access",
        "authority": "free_learner_app_entry_access",
    }


async def test_entry_state_allows_completed_onboarding_and_active_membership(
    async_client,
    monkeypatch,
) -> None:
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(),
        membership={"status": "active", "source": "purchase", "expires_at": None},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert _without_membership(payload) == {
        "can_enter_app": True,
        "onboarding_state": "completed",
        "onboarding_completed": True,
        "membership_active": True,
        "needs_onboarding": False,
        "needs_payment": False,
        "role": "learner",
        "pending_invitation_count": 0,
    }
    assert payload["membership"] == {
        "is_active": True,
        "lifecycle_state": "active",
        "future_billing_state": "unknown",
        "status": "active",
        "source": "purchase",
    }


async def test_entry_state_response_includes_backend_correlation_headers(
    async_client,
    monkeypatch,
) -> None:
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(),
        membership={"status": "active", "source": "purchase", "expires_at": None},
        headers={"X-Request-ID": "entry-state-request-1"},
    )

    assert response.status_code == 200, response.text
    assert response.headers.get("x-request-id") == "entry-state-request-1"
    backend_duration = float(response.headers["x-aveli-backend-duration-ms"])
    assert backend_duration >= 0


async def test_entry_state_allows_canceled_membership_until_backend_expiry(
    async_client,
    monkeypatch,
) -> None:
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(),
        membership={
            "status": "canceled",
            "source": "purchase",
            "expires_at": datetime.now(timezone.utc) + timedelta(days=1),
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert _without_membership(payload) == {
        "can_enter_app": True,
        "onboarding_state": "completed",
        "onboarding_completed": True,
        "membership_active": True,
        "needs_onboarding": False,
        "needs_payment": False,
        "role": "learner",
        "pending_invitation_count": 0,
    }
    assert payload["membership"]["lifecycle_state"] == "canceled_active_until_expiry"
    assert payload["membership"]["status"] == "canceled"


async def test_entry_state_membership_payload_exposes_cancellation_window(
    monkeypatch,
) -> None:
    from app.routes import entry_state

    expires_at = datetime(2099, 6, 1, tzinfo=timezone.utc)
    canceled_at = datetime(2099, 5, 1, tzinfo=timezone.utc)

    async def _fake_get_membership(user_id: str, *, conn=None) -> dict[str, object]:
        assert user_id == _current_user()["id"]
        return {
            "status": "canceled",
            "source": "purchase",
            "expires_at": expires_at,
            "canceled_at": canceled_at,
            "provider": "stripe",
            "provider_customer_id": "cus_canceled",
            "provider_subscription_id": "sub_canceled",
        }

    async def _fake_get_latest_paid_membership_payment(
        user_id: str,
        *,
        provider_subscription_id: str | None = None,
    ) -> None:
        assert user_id == _current_user()["id"]
        assert provider_subscription_id == "sub_canceled"
        return None

    monkeypatch.setattr(
        entry_state.memberships_repo,
        "get_membership",
        _fake_get_membership,
    )
    monkeypatch.setattr(
        entry_state.payments_repo,
        "get_latest_paid_membership_payment",
        _fake_get_latest_paid_membership_payment,
    )

    result = await entry_state.build_entry_state(_current_user())

    assert result.membership is not None
    assert result.membership["lifecycle_state"] == "canceled_active_until_expiry"
    assert result.membership["status"] == "canceled"
    assert result.membership["future_billing_state"] == "no_more_billing"
    assert result.membership["expires_at"] == expires_at
    assert result.membership["access_ends_at"] == expires_at
    assert result.membership["canceled_at"] == canceled_at
    assert result.membership["provider_subscription_id"] == "sub_canceled"


async def test_entry_state_membership_payload_exposes_latest_paid_renewal(
    monkeypatch,
) -> None:
    from app.routes import entry_state

    paid_at = datetime(2099, 2, 3, 12, 30, tzinfo=timezone.utc)
    payment_created_at = datetime(2099, 2, 3, 12, 40, tzinfo=timezone.utc)

    async def _fake_get_membership(user_id: str, *, conn=None) -> dict[str, object]:
        assert user_id == _current_user()["id"]
        return {
            "status": "active",
            "source": "purchase",
            "expires_at": datetime(2099, 3, 3, tzinfo=timezone.utc),
            "provider": "stripe",
            "provider_customer_id": "cus_active",
            "provider_subscription_id": "sub_active",
        }

    async def _fake_get_latest_paid_membership_payment(
        user_id: str,
        *,
        provider_subscription_id: str | None = None,
    ) -> dict[str, object]:
        assert user_id == _current_user()["id"]
        assert provider_subscription_id == "sub_active"
        return {
            "created_at": payment_created_at,
            "raw_payload": {
                "status_transitions": {
                    "paid_at": int(paid_at.timestamp()),
                },
            },
        }

    async def _fake_get_latest_cancel_subscription_intent(
        user_id: str,
        *,
        provider_subscription_id: str | None,
    ) -> None:
        assert user_id == _current_user()["id"]
        assert provider_subscription_id == "sub_active"
        return None

    monkeypatch.setattr(
        entry_state.memberships_repo,
        "get_membership",
        _fake_get_membership,
    )
    monkeypatch.setattr(
        entry_state.payments_repo,
        "get_latest_paid_membership_payment",
        _fake_get_latest_paid_membership_payment,
    )
    monkeypatch.setattr(
        entry_state.membership_support_repo,
        "get_latest_cancel_subscription_intent",
        _fake_get_latest_cancel_subscription_intent,
    )

    result = await entry_state.build_entry_state(_current_user())

    assert result.membership is not None
    assert result.membership["last_renewed_at"] == paid_at
    assert result.membership["future_billing_state"] == "renews"
    assert result.membership["next_billing_display"] == "3 mars 2099"
    assert result.membership["next_billing_at"] == datetime(
        2099,
        3,
        3,
        tzinfo=timezone.utc,
    )


async def test_entry_state_membership_payload_uses_payment_settlement_time(
    monkeypatch,
) -> None:
    from app.routes import entry_state

    payment_created_at = datetime(2026, 2, 3, 12, 40, tzinfo=timezone.utc)

    async def _fake_get_membership(user_id: str, *, conn=None) -> dict[str, object]:
        assert user_id == _current_user()["id"]
        return {
            "status": "active",
            "source": "purchase",
            "provider": "stripe",
            "provider_subscription_id": "sub_active",
        }

    async def _fake_get_latest_paid_membership_payment(
        user_id: str,
        *,
        provider_subscription_id: str | None = None,
    ) -> dict[str, object]:
        assert user_id == _current_user()["id"]
        assert provider_subscription_id == "sub_active"
        return {
            "created_at": payment_created_at,
            "raw_payload": {"id": "in_active"},
        }

    async def _fake_get_latest_cancel_subscription_intent(
        user_id: str,
        *,
        provider_subscription_id: str | None,
    ) -> None:
        assert user_id == _current_user()["id"]
        assert provider_subscription_id == "sub_active"
        return None

    monkeypatch.setattr(
        entry_state.memberships_repo,
        "get_membership",
        _fake_get_membership,
    )
    monkeypatch.setattr(
        entry_state.payments_repo,
        "get_latest_paid_membership_payment",
        _fake_get_latest_paid_membership_payment,
    )
    monkeypatch.setattr(
        entry_state.membership_support_repo,
        "get_latest_cancel_subscription_intent",
        _fake_get_latest_cancel_subscription_intent,
    )

    result = await entry_state.build_entry_state(_current_user())

    assert result.membership is not None
    assert result.membership["last_renewed_at"] == payment_created_at


async def test_entry_state_membership_payload_omits_missing_renewal_evidence(
    async_client,
    monkeypatch,
) -> None:
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(),
        membership={
            "status": "active",
            "source": "purchase",
            "provider": "stripe",
            "provider_subscription_id": "sub_active",
        },
        latest_paid_payment=None,
    )

    assert response.status_code == 200, response.text
    assert "last_renewed_at" not in response.json()["membership"]


async def test_entry_state_projects_verified_pending_cancel_without_mutating_lifecycle(
    async_client,
    monkeypatch,
) -> None:
    requested_at = datetime(2099, 2, 10, 12, 0, tzinfo=timezone.utc)
    period_end = datetime(2099, 3, 3, tzinfo=timezone.utc)

    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(),
        membership={
            "status": "active",
            "source": "purchase",
            "expires_at": period_end,
            "updated_at": datetime(2099, 2, 1, tzinfo=timezone.utc),
            "provider": "stripe",
            "provider_subscription_id": "sub_pending_cancel",
        },
        latest_cancel_intent={
            "created_at": requested_at,
            "info": {
                "subscription_id": "sub_pending_cancel",
                "cancel_at_period_end": True,
                "current_period_end": period_end.isoformat(),
            },
        },
        verified_cancel_subscription={
            "subscription_id": "sub_pending_cancel",
            "cancel_at_period_end": True,
            "current_period_end": period_end,
        },
    )

    assert response.status_code == 200, response.text
    membership = response.json()["membership"]
    assert membership["lifecycle_state"] == "active"
    assert membership["future_billing_state"] == "no_more_billing"
    assert membership["cancel_request_state"] == "pending_provider_confirmation"
    assert membership["can_reactivate"] is True
    assert "can_cancel_at_period_end" not in membership
    assert "can_purchase" not in membership
    assert _parse_response_datetime(membership["cancel_requested_at"]) == requested_at
    assert _parse_response_datetime(membership["cancel_effective_at"]) == period_end
    assert _parse_response_datetime(membership["access_ends_at"]) == period_end


async def test_entry_state_unverified_cancel_receipt_stays_pending_without_billing_claim(
    async_client,
    monkeypatch,
) -> None:
    period_end = datetime(2099, 3, 3, tzinfo=timezone.utc)

    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(),
        membership={
            "status": "active",
            "source": "purchase",
            "expires_at": period_end,
            "updated_at": datetime(2099, 2, 1, tzinfo=timezone.utc),
            "provider": "stripe",
            "provider_subscription_id": "sub_pending_cancel",
        },
        latest_cancel_intent={
            "created_at": datetime(2099, 2, 10, tzinfo=timezone.utc),
            "info": {
                "subscription_id": "sub_pending_cancel",
                "cancel_at_period_end": True,
                "current_period_end": period_end.isoformat(),
            },
        },
        verified_cancel_subscription=None,
    )

    assert response.status_code == 200, response.text
    membership = response.json()["membership"]
    assert membership["lifecycle_state"] == "active"
    assert membership["future_billing_state"] == "cancel_pending_provider_confirmation"
    assert membership["cancel_request_state"] == "pending_provider_confirmation"
    assert "can_reactivate" not in membership


async def test_entry_state_ignores_stale_cancel_intent_after_membership_update(
    async_client,
    monkeypatch,
) -> None:
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(),
        membership={
            "status": "active",
            "source": "purchase",
            "expires_at": datetime(2099, 3, 3, tzinfo=timezone.utc),
            "updated_at": datetime(2099, 2, 11, tzinfo=timezone.utc),
            "provider": "stripe",
            "provider_subscription_id": "sub_active",
        },
        latest_cancel_intent={
            "created_at": datetime(2099, 2, 10, tzinfo=timezone.utc),
            "info": {
                "subscription_id": "sub_active",
                "cancel_at_period_end": True,
                "current_period_end": "2099-03-03T00:00:00+00:00",
            },
        },
    )

    assert response.status_code == 200, response.text
    membership = response.json()["membership"]
    assert membership["future_billing_state"] == "renews"
    assert "cancel_request_state" not in membership


@pytest.mark.parametrize(
    ("membership", "expected_lifecycle", "expected_active"),
    [
        (None, "none", False),
        (
            {"status": "active", "source": "purchase", "expires_at": None},
            "active",
            True,
        ),
        (
            {"status": "past_due", "source": "purchase", "expires_at": None},
            "past_due",
            False,
        ),
        (
            {
                "status": "past_due",
                "source": "purchase",
                "expires_at": datetime.now(timezone.utc) + timedelta(days=20),
            },
            "past_due",
            True,
        ),
        (
            {
                "status": "past_due",
                "source": "purchase",
                "expires_at": datetime.now(timezone.utc) - timedelta(days=1),
            },
            "past_due",
            False,
        ),
        (
            {
                "status": "canceled",
                "source": "purchase",
                "expires_at": datetime.now(timezone.utc) + timedelta(days=7),
            },
            "canceled_active_until_expiry",
            True,
        ),
        (
            {"status": "expired", "source": "purchase", "expires_at": None},
            "expired",
            False,
        ),
        (
            {
                "status": "active",
                "source": "purchase",
                "expires_at": datetime.now(timezone.utc) - timedelta(days=1),
            },
            "expired",
            False,
        ),
    ],
)
async def test_entry_state_membership_lifecycle_projection(
    async_client,
    monkeypatch,
    membership,
    expected_lifecycle: str,
    expected_active: bool,
) -> None:
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(),
        membership=membership,
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["membership"]["lifecycle_state"] == expected_lifecycle
    assert payload["membership"]["is_active"] is expected_active
    assert payload["membership_active"] is expected_active


async def test_past_due_in_grace_enters_the_app_and_is_told_about_the_payment(
    async_client,
    monkeypatch,
) -> None:
    access_ends_at = datetime.now(timezone.utc) + timedelta(days=29)
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(),
        membership={
            "status": "past_due",
            "source": "purchase",
            "provider": "stripe",
            "provider_subscription_id": "sub_past_due",
            "expires_at": access_ends_at,
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["can_enter_app"] is True
    assert payload["needs_payment"] is False
    assert payload["needs_tier_election"] is False
    membership = payload["membership"]
    assert membership["lifecycle_state"] == "past_due"
    assert membership["future_billing_state"] == "payment_problem"
    assert datetime.fromisoformat(membership["access_ends_at"]) == access_ends_at
    assert "can_purchase" not in membership


async def test_past_due_after_grace_goes_to_checkout_not_tier_election(
    async_client,
    monkeypatch,
) -> None:
    """Avoid a new charge while Stripe is collecting an outstanding invoice after expiry."""
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(),
        membership={
            "status": "past_due",
            "source": "purchase",
            "provider": "stripe",
            "provider_subscription_id": "sub_past_due",
            "expires_at": datetime.now(timezone.utc) - timedelta(hours=1),
        },
        elected_tier=None,
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["can_enter_app"] is False
    assert payload["needs_payment"] is True
    assert payload["needs_tier_election"] is False


def test_membership_action_projection_reactivation_flags_are_backend_verified() -> None:
    from app.routes.entry_state import _membership_action_projection

    stripe_provider = {
        "provider": "stripe",
        "provider_customer_id": "cus_active",
        "provider_subscription_id": "sub_active",
    }
    membership = {
        "status": "active",
        "source": "purchase",
        "provider": "stripe",
        "provider_subscription_id": "sub_active",
    }

    verified_pending_cancel = _membership_action_projection(
        membership,
        lifecycle_state="active",
        provider_identity=stripe_provider,
        timeline_payload={
            "future_billing_state": "no_more_billing",
            "cancel_request_state": "pending_provider_confirmation",
        },
    )
    assert verified_pending_cancel == {
        "can_cancel_at_period_end": False,
        "can_reactivate": True,
        "can_purchase": False,
    }

    unverified_pending_cancel = _membership_action_projection(
        membership,
        lifecycle_state="active",
        provider_identity=stripe_provider,
        timeline_payload={
            "future_billing_state": "cancel_pending_provider_confirmation",
            "cancel_request_state": "pending_provider_confirmation",
        },
    )
    assert unverified_pending_cancel["can_reactivate"] is False
    assert unverified_pending_cancel["can_cancel_at_period_end"] is False
    assert unverified_pending_cancel["can_purchase"] is False

    active_renewing = _membership_action_projection(
        membership,
        lifecycle_state="active",
        provider_identity=stripe_provider,
        timeline_payload={"future_billing_state": "renews"},
    )
    assert active_renewing["can_cancel_at_period_end"] is True
    assert active_renewing["can_reactivate"] is False

    canceled_active = _membership_action_projection(
        {**membership, "status": "canceled"},
        lifecycle_state="canceled_active_until_expiry",
        provider_identity=stripe_provider,
        timeline_payload={"future_billing_state": "no_more_billing"},
    )
    assert canceled_active["can_reactivate"] is True
    assert canceled_active["can_cancel_at_period_end"] is False
    assert canceled_active["can_purchase"] is False

    expired = _membership_action_projection(
        {**membership, "status": "expired"},
        lifecycle_state="expired",
        provider_identity=stripe_provider,
        timeline_payload={"future_billing_state": "none"},
    )
    assert expired["can_purchase"] is True
    assert expired["can_reactivate"] is False


async def test_entry_state_projects_membership_timeline_actions(
    async_client,
    monkeypatch,
) -> None:
    active_response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(),
        membership={
            "status": "active",
            "source": "purchase",
            "expires_at": datetime(2099, 3, 3, tzinfo=timezone.utc),
            "provider": "stripe",
            "provider_subscription_id": "sub_active",
        },
    )
    assert active_response.status_code == 200, active_response.text
    active_membership = active_response.json()["membership"]
    assert active_membership["lifecycle_state"] == "active"
    assert active_membership["future_billing_state"] == "renews"
    assert active_membership["can_cancel_at_period_end"] is True
    assert "can_reactivate" not in active_membership
    assert "can_purchase" not in active_membership

    canceled_response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(),
        membership={
            "status": "canceled",
            "source": "purchase",
            "expires_at": datetime.now(timezone.utc) + timedelta(days=12),
            "provider": "stripe",
            "provider_subscription_id": "sub_canceled",
        },
    )
    assert canceled_response.status_code == 200, canceled_response.text
    canceled_membership = canceled_response.json()["membership"]
    assert canceled_membership["lifecycle_state"] == "canceled_active_until_expiry"
    assert canceled_membership["can_reactivate"] is True
    assert "can_cancel_at_period_end" not in canceled_membership
    assert "can_purchase" not in canceled_membership

    expired_response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(),
        membership={
            "status": "expired",
            "source": "purchase",
            "expires_at": None,
            "provider": "stripe",
            "provider_subscription_id": "sub_expired",
        },
    )
    assert expired_response.status_code == 200, expired_response.text
    expired_membership = expired_response.json()["membership"]
    assert expired_membership["lifecycle_state"] == "expired"
    assert expired_membership["can_purchase"] is True
    assert "can_cancel_at_period_end" not in expired_membership
    assert "can_reactivate" not in expired_membership


async def test_entry_state_denies_stale_active_expired_membership(
    async_client,
    monkeypatch,
) -> None:
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(),
        membership={
            "status": "active",
            "source": "purchase",
            "expires_at": datetime.now(timezone.utc) - timedelta(seconds=1),
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert _without_membership(payload) == {
        "can_enter_app": False,
        "onboarding_state": "completed",
        "onboarding_completed": True,
        "membership_active": False,
        "needs_onboarding": False,
        "needs_payment": True,
        "role": "learner",
        "pending_invitation_count": 0,
    }
    assert payload["membership"]["lifecycle_state"] == "expired"
    assert payload["membership"]["status"] == "active"


async def test_entry_state_handles_referral_membership_without_payment_prompt(
    async_client,
    monkeypatch,
) -> None:
    response = await _get_entry_state(
        async_client,
        monkeypatch,
        current_user=_current_user(),
        membership={
            "status": "inactive",
            "source": "referral",
            "expires_at": datetime.now(timezone.utc) + timedelta(days=7),
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert _without_membership(payload) == {
        "can_enter_app": False,
        "onboarding_state": "completed",
        "onboarding_completed": True,
        "membership_active": False,
        "needs_onboarding": False,
        "needs_payment": True,
        "role": "learner",
        "pending_invitation_count": 0,
    }
    assert payload["membership"]["lifecycle_state"] == "none"
    assert payload["membership"]["status"] == "inactive"


def test_entry_state_route_is_read_only_and_not_profile_backed() -> None:
    source = Path("backend/app/routes/entry_state.py").read_text(encoding="utf-8")

    assert "can_enter_app" in source
    assert "get_profile" not in source
    assert "profiles" not in source
    # The raw payment payload is forbidden; the computed timeline_payload is not.
    assert not re.search(r"\bpayload\.get\b", source)
    assert "token" not in source
    assert "upsert" not in source.lower()
    assert "insert" not in source.lower()
    assert "update" not in source.lower()
    assert "delete" not in source.lower()
