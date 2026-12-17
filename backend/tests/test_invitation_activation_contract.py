from __future__ import annotations

import inspect

import pytest
from fastapi.routing import APIRoute
from pydantic import ValidationError

from app import schemas
from app.repositories import auth as auth_repository_module
from app.repositories import invitations as invitation_repository_module
from app.routes import auth as auth_routes
from app.routes import invitations as invitation_routes
from app.schemas.invitations import InvitationEntryResponse
from app.services import email_service


_CANONICAL_ACTIVATION_FAILURE_CODES = {
    "INVITATION_NOT_FOUND",
    "INVITATION_EXPIRED",
    "INVITATION_REVOKED",
    "INVITATION_UNDELIVERABLE",
    "INVITATION_ALREADY_REDEEMED_BY_DIFFERENT_USER",
    "INVITATION_EMAIL_MISMATCH",
    "INVITATION_NO_ENTITLEMENT",
    "INVITATION_EXISTING_MEMBERSHIP_CONFLICT",
    "INVITATION_ATOMIC_REDEMPTION_FAILED",
}

_FORBIDDEN_ROUTE_AUTHORITY_FIELDS = {
    "route",
    "redirect",
    "redirect_to",
    "destination",
    "next",
    "home",
    "create_profile",
    "welcome",
}


def _activation_route() -> APIRoute:
    for route in auth_routes.router.routes:
        if (
            isinstance(route, APIRoute)
            and route.path == "/invitations/activate"
            and "POST" in route.methods
        ):
            return route
    pytest.fail(
        "POST /auth/invitations/activate must be registered on the auth router"
    )


def test_activation_endpoint_is_auth_owned_and_returns_auth_tokens() -> None:
    route = _activation_route()

    assert route.response_model is schemas.Token
    assert set(schemas.Token.model_fields) == {
        "access_token",
        "token_type",
        "refresh_token",
    }


def test_activation_request_accepts_token_and_password_only() -> None:
    request_model = getattr(schemas, "InvitationActivationRequest", None)

    assert request_model is not None
    assert set(request_model.model_fields) == {"token", "password"}

    parsed = request_model(token="INV123", password="secret-password")
    assert parsed.model_dump() == {
        "token": "INV123",
        "password": "secret-password",
    }
    with pytest.raises(ValidationError):
        request_model(
            token="INV123",
            password="secret-password",
            email="attacker@example.com",
        )


def test_activation_response_does_not_contain_route_authority() -> None:
    route = _activation_route()
    response_model = route.response_model

    assert response_model is schemas.Token
    assert not (_FORBIDDEN_ROUTE_AUTHORITY_FIELDS & set(response_model.model_fields))


def test_activation_endpoint_uses_locked_invitation_email_and_redeems_after_identity() -> None:
    route = _activation_route()
    source = inspect.getsource(route.endpoint)
    lowered = source.lower()

    assert "payload.email" not in lowered
    assert "recipient" in lowered or "locked" in lowered
    assert "password" in lowered
    assert "redeem_invitation" in lowered
    assert "create_access_token" in lowered
    assert "create_refresh_token" in lowered


def test_activation_endpoint_maps_canonical_invitation_failure_codes() -> None:
    source = inspect.getsource(auth_routes)

    for code in _CANONICAL_ACTIVATION_FAILURE_CODES:
        assert code in source


def test_invitation_email_uses_canonical_invite_link(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        email_service.settings,
        "frontend_base_url",
        "https://example.invalid",
    )
    url = email_service.build_invitation_url(" token with spaces ")

    assert url == "https://example.invalid/invite/token%20with%20spaces"
    assert "/create-profile" not in url
    assert "invitation_code" not in url


def test_invitation_entry_response_includes_backend_teacher_identity() -> None:
    fields = set(InvitationEntryResponse.model_fields)

    assert "teacher_display_name" in fields


def test_activation_auth_events_are_allowlisted_without_route_authority() -> None:
    assert "invitation_activation_success" in auth_routes._CANONICAL_AUTH_EVENT_TYPES
    assert "invitation_activation_failed" in auth_routes._CANONICAL_AUTH_EVENT_TYPES
    assert (
        "invitation_activation_success"
        in auth_repository_module._CANONICAL_AUTH_EVENT_TYPES
    )
    assert (
        "invitation_activation_failed"
        in auth_repository_module._CANONICAL_AUTH_EVENT_TYPES
    )

    source = inspect.getsource(auth_routes.activate_invitation)
    assert "invitation_activation_success" in source
    assert "invitation_activation_failed" in inspect.getsource(auth_routes)
    assert "payload.token" in source
    assert "payload.password" not in source[source.index("_record_auth_event") :]


def test_legacy_redeem_route_is_hard_quarantined() -> None:
    source = inspect.getsource(invitation_routes.redeem_invitation)

    assert "INVITATION_ACTIVATION_REQUIRED" in source
    assert "HTTP_410_GONE" in source
    assert "invitation_service.redeem_invitation" not in source


def test_redemption_boundary_remains_redeemed_last_for_activation_failures() -> None:
    source = inspect.getsource(
        invitation_repository_module.InvitationRepository.redeem_invitation_atomic
    )

    mark_redeemed_index = source.index("UPDATE app.invitations")
    commit_index = source.index("await conn.commit()")
    rollback_index = source.index("await conn.rollback()")

    assert "canonical_create_invitation_course_enrollment" in source
    assert "canonical_create_invitation_membership" in source
    assert "raise InvitationRepositoryError" in source[:mark_redeemed_index]
    assert mark_redeemed_index < commit_index < rollback_index
