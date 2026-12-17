from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fastapi import BackgroundTasks, HTTPException, Response
from starlette.requests import Request

from app import schemas
from app.repositories.invitations import (
    INVITATION_ALREADY_REDEEMED_BY_DIFFERENT_USER,
    INVITATION_CHECKOUT_RECONCILIATION_REQUIRED,
    INVITATION_EXISTING_MEMBERSHIP_CONFLICT,
    InvitationRepositoryError,
)
from app.routes import auth as auth_routes
from app.routes import entry_state as entry_routes
from app.services import email_verification, supabase_auth
from app.services.email_tokens import (
    EmailTokenError,
    create_email_token,
    verify_email_token_claims,
)
from app.services.invitation_activation_service import (
    INVITATION_IDENTITY_CONFLICT,
    InvitationActivationService,
)
from app.services.invitation_service import InvitationServiceError, invitation_service

USER_ID = "a2f32b69-8498-5ebd-b47a-79a120c8925c"
OTHER_ID = "f569cb58-df59-5e6d-85fb-39e772f90811"
INVITATION_ID = "20c44d66-f626-534c-83c9-bcd0553f40c2"
EMAIL = "learner@example.com"
INVITATION_TOKEN = "test-invitation-intent"
PASSWORD = "test-only-password"
CURRENT = {"id": USER_ID, "email": EMAIL, "role": "learner", "onboarding_state": "incomplete"}

pytestmark = pytest.mark.anyio


def _request() -> Request:
    return Request({"type": "http", "method": "POST", "path": "/auth/invitations/activate", "headers": []})


@pytest.fixture
def activation_io(monkeypatch):
    entry = {
        "valid": True,
        "expired": False,
        "redeemed": False,
        "requires_auth": True,
        "email": EMAIL,
        "teacher_display_name": "Teacher",
        "has_membership": True,
        "has_course_access": True,
    }
    row = {"status": "active", "redeemed_by_user_id": None}
    read_context = AsyncMock(return_value=(entry, row))
    lookup = AsyncMock(return_value=None)
    create = AsyncMock(return_value=USER_ID)
    authenticate = AsyncMock(return_value=USER_ID)
    redeem = AsyncMock(return_value={"status": "redeemed"})
    claims = AsyncMock(return_value={"role": "learner"})
    monkeypatch.setattr(invitation_service, "read_invitation_entry_context", read_context)
    monkeypatch.setattr(invitation_service, "resolve_activation_recipient_email", AsyncMock(return_value=EMAIL))
    monkeypatch.setattr(invitation_service, "redeem_invitation", redeem)
    monkeypatch.setattr(auth_routes.models, "get_user_by_email", lookup)
    monkeypatch.setattr(auth_routes.models, "create_user", create)
    monkeypatch.setattr(auth_routes.models, "authenticate_user", authenticate)
    monkeypatch.setattr(auth_routes, "_token_claims", claims)
    monkeypatch.setattr(auth_routes, "create_access_token", lambda *args, **kwargs: "test-access")
    monkeypatch.setattr(auth_routes, "create_refresh_token", lambda *args: ("test-refresh", "test-jti", 1))
    monkeypatch.setattr(auth_routes.models, "register_refresh_token", AsyncMock())
    monkeypatch.setattr(auth_routes, "_record_auth_event", AsyncMock())
    monkeypatch.setattr(auth_routes, "_record_invitation_activation_failure", AsyncMock())
    monkeypatch.setattr(auth_routes, "_reset_login_rate_limit", lambda *args: None)
    monkeypatch.setattr(auth_routes, "_enforce_login_rate_limit", lambda *args: True)
    return {
        "entry": entry, "row": row, "lookup": lookup, "create": create,
        "authenticate": authenticate, "redeem": redeem, "claims": claims,
        "read_context": read_context,
    }


@pytest.mark.parametrize(
    ("existing", "current", "expected_action", "can_reset"),
    [
        (False, None, "create_password", False),
        (True, None, "authenticate", True),
        (True, CURRENT, "continue", False),
        (True, {**CURRENT, "email": "other@example.com"}, "account_mismatch", False),
    ],
)
async def test_entry_actions_come_from_backend_identity(
    activation_io, existing, current, expected_action, can_reset
):
    activation_io["lookup"].return_value = CURRENT if existing else None
    result = await InvitationActivationService().read_entry(
        token=INVITATION_TOKEN, current_user=current
    )
    assert result["email"] == EMAIL
    assert result["next_action"] == expected_action
    assert result["password_reset_allowed"] is can_reset
    activation_io["create"].assert_not_awaited()
    activation_io["redeem"].assert_not_awaited()


@pytest.mark.parametrize(
    ("current", "action"),
    [(CURRENT, "continue"), (None, "authenticate"), ({**CURRENT, "id": OTHER_ID}, "account_mismatch")],
)
async def test_reopened_redeemed_invitation_is_bound_to_original_user_id(activation_io, current, action):
    activation_io["entry"].update(valid=False, redeemed=True, expired=True)
    activation_io["row"].update(status="redeemed", redeemed_by_user_id=USER_ID)
    result = await InvitationActivationService().read_entry(token=INVITATION_TOKEN, current_user=current)
    assert result["next_action"] == action
    assert result["redeemed"] is True


@pytest.mark.parametrize(("expired", "action"), [(False, "unavailable"), (True, "expired")])
async def test_unusable_invitation_never_discovers_or_creates_identity(activation_io, expired, action):
    activation_io["entry"].update(valid=False, expired=expired)
    result = await InvitationActivationService().read_entry(token=INVITATION_TOKEN, current_user=None)
    assert result["next_action"] == action
    activation_io["lookup"].assert_not_awaited()
    activation_io["create"].assert_not_awaited()


async def test_temporary_entry_read_error_is_not_reported_as_invalid_invitation(activation_io):
    activation_io["read_context"].side_effect = RuntimeError("temporary database outage")
    with pytest.raises(RuntimeError):
        await InvitationActivationService().read_entry(token=INVITATION_TOKEN, current_user=None)


async def test_matching_session_activates_without_password_or_signup(activation_io):
    result = await auth_routes.activate_invitation(
        schemas.InvitationActivationRequest(token=INVITATION_TOKEN), _request(), CURRENT
    )
    assert result.access_token == "test-access"
    assert result.refresh_token == "test-refresh"
    activation_io["create"].assert_not_awaited()
    activation_io["authenticate"].assert_not_awaited()
    activation_io["redeem"].assert_awaited_once_with(code=INVITATION_TOKEN, user_id=USER_ID, email=EMAIL)


async def test_existing_signup_is_resolved_without_creating_another_identity(activation_io):
    activation_io["lookup"].return_value = CURRENT
    result = await auth_routes.activate_invitation(
        schemas.InvitationActivationRequest(token=INVITATION_TOKEN, password=PASSWORD), _request(), None
    )
    assert result.access_token == "test-access"
    activation_io["create"].assert_not_awaited()
    activation_io["authenticate"].assert_awaited_once_with(EMAIL, PASSWORD)


async def test_signup_race_continues_with_proven_existing_identity(activation_io):
    activation_io["create"].side_effect = supabase_auth.SupabaseAuthConflictError("already registered")
    await auth_routes.activate_invitation(
        schemas.InvitationActivationRequest(token=INVITATION_TOKEN, password=PASSWORD), _request(), None
    )
    activation_io["authenticate"].assert_awaited_once_with(EMAIL, PASSWORD)
    assert activation_io["redeem"].await_args.kwargs["user_id"] == USER_ID


@pytest.mark.parametrize(
    ("failure", "status_code", "code"),
    [
        (supabase_auth.SupabaseAuthInvalidCredentialsError("invalid credentials"), 422, "INVITATION_INVALID_PASSWORD"),
        (
            supabase_auth.SupabaseAuthEmailNotConfirmedError("email not confirmed"),
            409,
            "INVITATION_EMAIL_CONFIRMATION_REQUIRED",
        ),
    ],
)
async def test_identity_failures_are_domain_errors_not_session_expiry(activation_io, failure, status_code, code):
    activation_io["lookup"].return_value = CURRENT
    activation_io["authenticate"].side_effect = failure
    with pytest.raises(HTTPException) as caught:
        await auth_routes.activate_invitation(
            schemas.InvitationActivationRequest(token=INVITATION_TOKEN, password=PASSWORD), _request(), None
        )
    assert caught.value.status_code == status_code
    assert caught.value.detail == {"code": code}
    activation_io["redeem"].assert_not_awaited()


async def test_missing_password_without_verified_session_fails_before_signup(activation_io):
    with pytest.raises(HTTPException) as caught:
        await auth_routes.activate_invitation(
            schemas.InvitationActivationRequest(token=INVITATION_TOKEN), _request(), None
        )
    assert caught.value.status_code == 422
    assert caught.value.detail == {"code": "INVITATION_PASSWORD_REQUIRED"}
    activation_io["create"].assert_not_awaited()
    activation_io["redeem"].assert_not_awaited()


async def test_wrong_session_cannot_switch_identity_or_grant_access(activation_io):
    with pytest.raises(HTTPException) as caught:
        await auth_routes.activate_invitation(
            schemas.InvitationActivationRequest(token=INVITATION_TOKEN, password=PASSWORD),
            _request(),
            {**CURRENT, "email": "other@example.com"},
        )
    assert caught.value.status_code == 403
    activation_io["create"].assert_not_awaited()
    activation_io["authenticate"].assert_not_awaited()
    activation_io["redeem"].assert_not_awaited()


async def test_redeemed_invitation_never_recreates_a_missing_original_account(activation_io):
    activation_io["entry"].update(valid=False, redeemed=True)
    activation_io["row"].update(status="redeemed", redeemed_by_user_id=USER_ID)
    activation_io["authenticate"].return_value = OTHER_ID
    with pytest.raises(InvitationServiceError) as caught:
        await InvitationActivationService().resolve_identity(
            token=INVITATION_TOKEN, locked_recipient_email=EMAIL, password=PASSWORD, current_user=None
        )
    assert caught.value.code == INVITATION_ALREADY_REDEEMED_BY_DIFFERENT_USER
    activation_io["create"].assert_not_awaited()


async def test_projection_identity_conflict_cannot_reassign_the_grant(activation_io):
    activation_io["lookup"].return_value = {**CURRENT, "id": OTHER_ID}
    with pytest.raises(InvitationServiceError) as caught:
        await InvitationActivationService().resolve_identity(
            token=INVITATION_TOKEN, locked_recipient_email=EMAIL, password=PASSWORD, current_user=None
        )
    assert caught.value.code == INVITATION_IDENTITY_CONFLICT
    activation_io["create"].assert_not_awaited()


async def test_inactive_subject_is_rejected_before_entitlement_write(activation_io):
    activation_io["claims"].side_effect = HTTPException(status_code=403, detail="account_disabled")
    with pytest.raises(HTTPException):
        await auth_routes.activate_invitation(
            schemas.InvitationActivationRequest(token=INVITATION_TOKEN), _request(), CURRENT
        )
    activation_io["redeem"].assert_not_awaited()


async def test_retry_after_grant_failure_preserves_the_created_identity(activation_io):
    async def create(email, password):
        activation_io["lookup"].return_value = CURRENT
        return USER_ID

    activation_io["create"].side_effect = create
    activation_io["redeem"].side_effect = [
        InvitationServiceError(INVITATION_EXISTING_MEMBERSHIP_CONFLICT),
        {"status": "redeemed"},
    ]
    request = schemas.InvitationActivationRequest(token=INVITATION_TOKEN, password=PASSWORD)
    with pytest.raises(HTTPException):
        await auth_routes.activate_invitation(request, _request(), None)
    await auth_routes.activate_invitation(request, _request(), None)
    activation_io["create"].assert_awaited_once()
    activation_io["authenticate"].assert_awaited_once_with(EMAIL, PASSWORD)
    assert {call.kwargs["user_id"] for call in activation_io["redeem"].await_args_list} == {USER_ID}


async def test_reply_loss_after_redemption_can_resume_without_new_identity(activation_io):
    activation_io["entry"].update(valid=False, redeemed=True)
    activation_io["row"].update(status="redeemed", redeemed_by_user_id=USER_ID)
    await auth_routes.activate_invitation(
        schemas.InvitationActivationRequest(token=INVITATION_TOKEN), _request(), CURRENT
    )
    await auth_routes.activate_invitation(
        schemas.InvitationActivationRequest(token=INVITATION_TOKEN), _request(), CURRENT
    )
    activation_io["create"].assert_not_awaited()
    assert activation_io["redeem"].await_count == 2


async def test_password_reset_binds_intent_to_recipient_before_sending(activation_io):
    activation_io["lookup"].return_value = CURRENT
    tasks = BackgroundTasks()
    result = await auth_routes.forgot_password(
        schemas.AuthForgotPasswordRequest(email=EMAIL, invitation_token=INVITATION_TOKEN), tasks
    )
    assert result == {"status": "ok"}
    assert tasks.tasks[0].kwargs["invitation_token"] == INVITATION_TOKEN
    assert tasks.tasks[0].kwargs["email"] == EMAIL
    with pytest.raises(HTTPException) as caught:
        await auth_routes.forgot_password(
            schemas.AuthForgotPasswordRequest(email="other@example.com", invitation_token=INVITATION_TOKEN),
            BackgroundTasks(),
        )
    assert caught.value.status_code == 403


async def test_reset_recovers_signed_invitation_path_on_same_account(activation_io, monkeypatch):
    token = create_email_token(EMAIL, "reset", 10, invitation_token=INVITATION_TOKEN, recipient_user_id=USER_ID)
    monkeypatch.setattr(email_verification.repositories, "get_user_by_email", AsyncMock(return_value=CURRENT))
    update = AsyncMock()
    monkeypatch.setattr(email_verification.models, "update_user_password", update)
    monkeypatch.setattr(email_verification.repositories, "revoke_refresh_tokens_for_user", AsyncMock())
    result = await email_verification.reset_password_with_token(token, PASSWORD)
    assert result["invitation_entry_path"] == f"/invite/{INVITATION_TOKEN}"
    update.assert_awaited_once_with(USER_ID, PASSWORD)
    activation_io["create"].assert_not_awaited()
    activation_io["redeem"].assert_not_awaited()


async def test_reset_transport_rejects_tampered_or_wrong_purpose_continuation():
    token = create_email_token(EMAIL, "reset", 10, invitation_token=INVITATION_TOKEN, recipient_user_id=USER_ID)
    payload, signature = token.rsplit(".", 1)
    replacement = "A" if signature[0] != "A" else "B"
    with pytest.raises(EmailTokenError):
        verify_email_token_claims(payload + "." + replacement + signature[1:], "reset")
    with pytest.raises(EmailTokenError):
        create_email_token(EMAIL, "verify", 10, invitation_token=INVITATION_TOKEN, recipient_user_id=USER_ID)


async def test_pending_invitation_accept_uses_verified_subject_without_signup(activation_io, monkeypatch):
    accept = AsyncMock(return_value={"status": "redeemed"})
    monkeypatch.setattr(invitation_service.repository, "redeem_invitation_id_atomic", accept)
    result = await auth_routes.accept_pending_invitation(UUID(INVITATION_ID), CURRENT, _request())
    assert result.access_token == "test-access"
    accept.assert_awaited_once_with(invitation_id=INVITATION_ID, user_id=USER_ID, user_email=EMAIL)
    activation_io["create"].assert_not_awaited()


async def test_pending_rejection_does_not_mint_new_auth_tokens(activation_io, monkeypatch):
    monkeypatch.setattr(
        invitation_service.repository, "redeem_invitation_id_atomic",
        AsyncMock(side_effect=InvitationRepositoryError("INVITATION_NOT_FOUND")),
    )
    with pytest.raises(HTTPException) as caught:
        await auth_routes.accept_pending_invitation(UUID(INVITATION_ID), CURRENT, _request())
    assert caught.value.status_code == 404
    auth_routes.models.register_refresh_token.assert_not_awaited()


async def test_pending_count_does_not_fabricate_membership_or_app_entry(activation_io, monkeypatch):
    monkeypatch.setattr(entry_routes.memberships_repo, "get_membership", AsyncMock(return_value=None))
    monkeypatch.setattr(entry_routes, "_free_learner_app_entry_access_enabled", lambda: False)
    counter = AsyncMock(return_value=2)
    monkeypatch.setattr(invitation_service.repository, "count_pending_for_user", counter)
    result = await entry_routes.get_entry_state(CURRENT, Response())
    assert result.pending_invitation_count == 2
    assert result.needs_payment is True
    assert result.membership_active is False
    assert result.can_enter_app is False
    assert result.needs_onboarding is True
    counter.assert_awaited_once_with(user_id=USER_ID, email=EMAIL)


async def test_protected_entry_checks_do_not_repeat_pending_discovery(activation_io, monkeypatch):
    monkeypatch.setattr(entry_routes.memberships_repo, "get_membership", AsyncMock(return_value=None))
    monkeypatch.setattr(entry_routes, "_free_learner_app_entry_access_enabled", lambda: False)
    counter = AsyncMock()
    monkeypatch.setattr(invitation_service.repository, "count_pending_for_user", counter)
    await entry_routes.build_entry_state(CURRENT)
    counter.assert_not_awaited()


async def test_invitation_password_attempt_uses_existing_login_rate_limit(activation_io, monkeypatch):
    monkeypatch.setattr(auth_routes, "_enforce_login_rate_limit", lambda *args: False)
    with pytest.raises(HTTPException) as caught:
        await auth_routes.activate_invitation(
            schemas.InvitationActivationRequest(token=INVITATION_TOKEN, password=PASSWORD),
            _request(), None,
        )
    assert caught.value.status_code == 429
    activation_io["authenticate"].assert_not_awaited()
    activation_io["create"].assert_not_awaited()
    activation_io["redeem"].assert_not_awaited()


async def test_existing_session_continuation_does_not_consume_password_attempts(activation_io, monkeypatch):
    def unexpected_limit(*args):
        pytest.fail("A verified session requires no password attempt")

    monkeypatch.setattr(auth_routes, "_enforce_login_rate_limit", unexpected_limit)
    result = await auth_routes.activate_invitation(
        schemas.InvitationActivationRequest(token=INVITATION_TOKEN), _request(), CURRENT
    )
    assert result.access_token == "test-access"


async def test_invitation_provider_outage_is_retryable_without_grant_or_account_replacement(activation_io):
    activation_io["lookup"].return_value = CURRENT
    activation_io["authenticate"].side_effect = supabase_auth.SupabaseAuthError("provider unavailable")
    with pytest.raises(HTTPException) as caught:
        await auth_routes.activate_invitation(
            schemas.InvitationActivationRequest(token=INVITATION_TOKEN, password=PASSWORD),
            _request(), None,
        )
    assert caught.value.status_code == 502
    assert caught.value.detail == "auth_provider_unavailable"
    activation_io["create"].assert_not_awaited()
    activation_io["redeem"].assert_not_awaited()
    auth_routes.models.register_refresh_token.assert_not_awaited()


async def test_invitation_reset_cannot_follow_reused_email_to_recreated_subject(activation_io, monkeypatch):
    token = create_email_token(
        EMAIL, "reset", 10, invitation_token=INVITATION_TOKEN, recipient_user_id=USER_ID
    )
    monkeypatch.setattr(
        email_verification.repositories, "get_user_by_email",
        AsyncMock(return_value={**CURRENT, "id": OTHER_ID}),
    )
    update = AsyncMock()
    monkeypatch.setattr(email_verification.models, "update_user_password", update)
    with pytest.raises(email_verification.InvalidPasswordResetTokenError):
        await email_verification.reset_password_with_token(token, PASSWORD)
    update.assert_not_awaited()


async def test_reset_invalid_invitation_cannot_supply_continuation_path(activation_io, monkeypatch):
    token = create_email_token(
        EMAIL, "reset", 10, invitation_token=INVITATION_TOKEN, recipient_user_id=USER_ID
    )
    monkeypatch.setattr(email_verification.repositories, "get_user_by_email", AsyncMock(return_value=CURRENT))
    monkeypatch.setattr(email_verification.models, "update_user_password", AsyncMock())
    monkeypatch.setattr(email_verification.repositories, "revoke_refresh_tokens_for_user", AsyncMock())
    monkeypatch.setattr(
        invitation_service, "resolve_activation_recipient_email",
        AsyncMock(side_effect=InvitationServiceError("INVITATION_REVOKED")),
    )
    result = await email_verification.reset_password_with_token(token, PASSWORD)
    assert result == {"status": "password_reset", "email": EMAIL}
    activation_io["redeem"].assert_not_awaited()


async def test_reset_read_failure_does_not_change_password_before_error(activation_io, monkeypatch):
    token = create_email_token(
        EMAIL, "reset", 10, invitation_token=INVITATION_TOKEN, recipient_user_id=USER_ID
    )
    monkeypatch.setattr(email_verification.repositories, "get_user_by_email", AsyncMock(return_value=CURRENT))
    update = AsyncMock()
    monkeypatch.setattr(email_verification.models, "update_user_password", update)
    monkeypatch.setattr(
        invitation_service, "resolve_activation_recipient_email",
        AsyncMock(side_effect=RuntimeError("temporary database outage")),
    )
    with pytest.raises(RuntimeError):
        await email_verification.reset_password_with_token(token, PASSWORD)
    update.assert_not_awaited()


async def test_reset_background_transport_preserves_signed_subject_binding(activation_io, monkeypatch):
    send = AsyncMock()
    monkeypatch.setattr(auth_routes, "send_password_reset_email", send)
    await auth_routes._send_password_reset_email_safely(
        email=EMAIL, user_id=USER_ID, invitation_token=INVITATION_TOKEN
    )
    send.assert_awaited_once_with(
        EMAIL, invitation_token=INVITATION_TOKEN, recipient_user_id=USER_ID
    )


async def test_auth_event_persistence_uses_identity_and_hash_without_email_or_raw_invitation(monkeypatch):
    persist = AsyncMock()
    monkeypatch.setattr(auth_routes.models, "record_auth_event", persist)
    metadata = auth_routes._invitation_activation_event_metadata(
        token=INVITATION_TOKEN, stage="completed", extra={"identity_resolution": "existing_session"}
    )
    await auth_routes._record_auth_event(
        user_id=USER_ID, email=EMAIL, event="invitation_activation_success",
        request=_request(), metadata=metadata,
    )
    stored = persist.await_args.kwargs
    assert stored["actor_user_id"] == USER_ID and stored["subject_user_id"] == USER_ID
    assert stored["metadata"]["invitation_token_hash"] == auth_routes.hash_invitation_code(INVITATION_TOKEN)
    assert INVITATION_TOKEN not in json.dumps(stored)
    assert EMAIL not in json.dumps(stored)
    assert "request" not in stored


async def test_password_reset_transport_error_log_does_not_include_sensitive_exception_data(monkeypatch, caplog):
    monkeypatch.setattr(auth_routes, "send_password_reset_email", AsyncMock(
        side_effect=RuntimeError(f"synthetic transport {EMAIL} {INVITATION_TOKEN} {PASSWORD}")
    ))
    await auth_routes._send_password_reset_email_safely(
        email=EMAIL, user_id=USER_ID, invitation_token=INVITATION_TOKEN
    )
    assert "error_type=RuntimeError" in caplog.text
    assert all(value not in caplog.text for value in (EMAIL, INVITATION_TOKEN, PASSWORD))


async def test_pending_list_is_bound_to_canonical_subject_without_grant(activation_io, monkeypatch):
    rows = [{
        "invitation_id": INVITATION_ID,
        "teacher_display_name": "Teacher",
        "has_membership": True,
        "membership_duration": {"unit": "months", "value": 12},
        "courses": [],
        "expires_at": "2026-10-07T10:00:00Z",
    }]
    listing = AsyncMock(return_value=rows)
    monkeypatch.setattr(invitation_service.repository, "list_pending_for_user", listing)
    result = await auth_routes.pending_invitations({**CURRENT, "email": " Learner@Example.com "})
    assert result == {"invitations": rows}
    listing.assert_awaited_once_with(user_id=USER_ID, email=EMAIL)
    activation_io["redeem"].assert_not_awaited()


async def test_pending_invitation_does_not_block_already_eligible_member(activation_io, monkeypatch):
    membership = {
        "status": "active", "source": "invitation",
        "expires_at": datetime.now(timezone.utc) + timedelta(days=30),
    }
    monkeypatch.setattr(entry_routes.memberships_repo, "get_membership", AsyncMock(return_value=membership))
    monkeypatch.setattr(entry_routes, "_free_learner_app_entry_access_enabled", lambda: False)
    monkeypatch.setattr(invitation_service.repository, "count_pending_for_user", AsyncMock(return_value=1))
    result = await entry_routes.get_entry_state({**CURRENT, "onboarding_state": "completed"}, Response())
    assert result.pending_invitation_count == 1
    assert result.can_enter_app is True
    assert result.membership_active is True
    assert result.needs_payment is False


async def test_reused_recipient_email_does_not_offer_reset_for_former_redeemer(activation_io):
    activation_io["entry"].update(valid=False, redeemed=True)
    activation_io["row"].update(status="redeemed", redeemed_by_user_id=USER_ID)
    activation_io["lookup"].return_value = {**CURRENT, "id": OTHER_ID}
    result = await InvitationActivationService().read_entry(
        token=INVITATION_TOKEN, current_user=None
    )
    assert result["next_action"] == "unavailable"
    assert result["password_reset_allowed"] is False
    activation_io["create"].assert_not_awaited()


async def test_pending_endpoints_require_authentication_before_repository_access(
    activation_io, monkeypatch, async_client
):
    listing = AsyncMock()
    accepting = AsyncMock()
    monkeypatch.setattr(invitation_service.repository, "list_pending_for_user", listing)
    monkeypatch.setattr(invitation_service.repository, "redeem_invitation_id_atomic", accepting)
    response = await async_client.get("/auth/invitations/pending")
    assert response.status_code == 401
    response = await async_client.post(f"/auth/invitations/{INVITATION_ID}/accept")
    assert response.status_code == 401
    listing.assert_not_awaited()
    accepting.assert_not_awaited()


async def test_optional_session_drives_http_invitation_action_and_continuation(
    activation_io, async_client
):
    from app.invitation_auth import get_optional_invitation_user
    from app.main import app

    async def matching_session():
        return CURRENT

    app.dependency_overrides[get_optional_invitation_user] = matching_session
    try:
        response = await async_client.get(f"/invitations/{INVITATION_TOKEN}/entry")
        assert response.status_code == 200, response.text
        assert response.json()["next_action"] == "continue"
        response = await async_client.post(
            "/auth/invitations/activate", json={"token": INVITATION_TOKEN}
        )
        assert response.status_code == 200, response.text
        assert response.json() == {
            "access_token": "test-access", "refresh_token": "test-refresh", "token_type": "bearer"
        }
        activation_io["create"].assert_not_awaited()
        activation_io["authenticate"].assert_not_awaited()
    finally:
        app.dependency_overrides.pop(get_optional_invitation_user, None)


@pytest.mark.parametrize("pending_accept", [False, True])
async def test_checkout_reconciliation_http_refusal_keeps_identity_for_explicit_retry(
    activation_io, monkeypatch, async_client, pending_accept
):
    from app.auth import get_current_user
    from app.invitation_auth import get_optional_invitation_user
    from app.main import app

    async def matching_session():
        return CURRENT

    if pending_accept:
        redeem = AsyncMock(side_effect=[
            InvitationRepositoryError(INVITATION_CHECKOUT_RECONCILIATION_REQUIRED),
            {"status": "redeemed"},
        ])
        monkeypatch.setattr(invitation_service.repository, "redeem_invitation_id_atomic", redeem)
        path, body = f"/auth/invitations/{INVITATION_ID}/accept", {}
    else:
        redeem = activation_io["redeem"]
        redeem.side_effect = [
            InvitationServiceError(INVITATION_CHECKOUT_RECONCILIATION_REQUIRED),
            {"status": "redeemed"},
        ]
        path, body = "/auth/invitations/activate", {"token": INVITATION_TOKEN}

    app.dependency_overrides[get_current_user] = matching_session
    app.dependency_overrides[get_optional_invitation_user] = matching_session
    try:
        response = await async_client.post(path, json=body)
        assert response.status_code == 409, response.text
        assert response.json() == {
            "detail": {"code": INVITATION_CHECKOUT_RECONCILIATION_REQUIRED}
        }
        auth_routes.models.register_refresh_token.assert_not_awaited()
        response = await async_client.post(path, json=body)
        assert response.status_code == 200, response.text
        assert {call.kwargs["user_id"] for call in redeem.await_args_list} == {USER_ID}
        activation_io["create"].assert_not_awaited()
        activation_io["authenticate"].assert_not_awaited()
        auth_routes.models.register_refresh_token.assert_awaited_once()
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_optional_invitation_user, None)


@pytest.mark.parametrize("authorization", ["Bearer synthetic-expired", "Bearer", "Basic synthetic-value"])
async def test_present_invalid_session_returns_401_before_invitation_actions(
    activation_io, monkeypatch, async_client, authorization
):
    from app import auth as canonical_auth

    monkeypatch.setattr(canonical_auth, "_decode_access_token", lambda token: (
        {"sub": OTHER_ID, "exp": 1, "token_type": "access"}, "local"
    ))
    headers = {"Authorization": authorization}
    response = await async_client.get(f"/invitations/{INVITATION_TOKEN}/entry", headers=headers)
    assert response.status_code == 401
    response = await async_client.post(
        "/auth/invitations/activate", headers=headers,
        json={"token": INVITATION_TOKEN, "password": PASSWORD},
    )
    assert response.status_code == 401
    activation_io["read_context"].assert_not_awaited()
    activation_io["lookup"].assert_not_awaited()
    activation_io["create"].assert_not_awaited()
    activation_io["authenticate"].assert_not_awaited()
    activation_io["redeem"].assert_not_awaited()


async def test_valid_bearer_is_revalidated_as_the_same_account_before_continuation(
    activation_io, monkeypatch, async_client
):
    from app import auth as canonical_auth

    monkeypatch.setattr(canonical_auth, "_decode_access_token", lambda token: (
        {"sub": OTHER_ID, "exp": 9999999999, "token_type": "access"}, "local"
    ))
    build = AsyncMock(return_value={**CURRENT, "id": OTHER_ID, "email": "other@example.com"})
    monkeypatch.setattr(canonical_auth, "_build_current_user", build)
    headers = {"Authorization": "Bearer synthetic-current"}
    response = await async_client.get(f"/invitations/{INVITATION_TOKEN}/entry", headers=headers)
    assert response.status_code == 200 and response.json()["next_action"] == "account_mismatch"
    response = await async_client.post(
        "/auth/invitations/activate", headers=headers,
        json={"token": INVITATION_TOKEN, "password": PASSWORD},
    )
    assert response.status_code == 403
    assert build.await_count == 2
    activation_io["authenticate"].assert_not_awaited()
    activation_io["create"].assert_not_awaited()
    activation_io["redeem"].assert_not_awaited()


async def test_anonymous_http_activation_reports_actionable_password_requirement(
    activation_io, async_client
):
    response = await async_client.post(
        "/auth/invitations/activate", json={"token": INVITATION_TOKEN}
    )
    assert response.status_code == 422, response.text
    payload = response.json()
    assert payload == {"detail": {"code": "INVITATION_PASSWORD_REQUIRED"}}
    activation_io["redeem"].assert_not_awaited()


@pytest.mark.parametrize(
    ("code", "status", "message"),
    [
        ("INVITATION_NOT_FOUND", 404, "Inbjudan kunde inte hittas. Öppna länken i ditt inbjudningsmejl."),
        ("INVITATION_EXPIRED", 410, "Inbjudan har gått ut. Kontakta din lärare för en ny inbjudan."),
        ("INVITATION_EMAIL_MISMATCH", 403, "Använd e-postadressen som inbjudan är skickad till."),
    ],
)
async def test_invitation_reset_http_failure_keeps_domain_code_and_swedish_message(
    activation_io, monkeypatch, async_client, code, status, message
):
    monkeypatch.setattr(
        invitation_service, "resolve_activation_recipient_email",
        AsyncMock(side_effect=InvitationServiceError(code)),
    )
    response = await async_client.post(
        "/auth/forgot-password", json={"email": EMAIL, "invitation_token": INVITATION_TOKEN}
    )
    assert response.status_code == status, response.text
    assert response.json() == {"status": "error", "error_code": code, "message": message}
