from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from jose import jwt

from app.config import settings
from app.main import app
from app.routes import auth as auth_routes
from app.services import email_verification
from app.services.email_service import EmailDeliveryResult
from app.services.email_tokens import (
    EmailTokenError,
    create_email_token,
    verify_email_token,
)
from .utils import current_test_headers


def _unique_email(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}@example.com"


def _reset_url_from_text_body(text_body: str) -> str:
    for line in text_body.splitlines():
        if "/reset-password?" in line:
            return line.strip()
    raise AssertionError("reset-password URL missing from text body")


def _reset_fragment_from_url(reset_url: str):
    parsed = urlparse(reset_url)
    fragment = urlparse(parsed.fragment)
    return parsed, fragment


@pytest.fixture
async def auth_client(anyio_backend):
    if anyio_backend != "asyncio":
        pytest.skip("Email flow tests require asyncio")

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
        headers=current_test_headers(),
    ) as client:
        yield client


def test_verify_email_token_success():
    token = create_email_token("User@example.com", "verify", 15)

    assert verify_email_token(token, "verify") == "user@example.com"


def test_verify_email_token_expired():
    token = jwt.encode(
        {
            "sub": "expired@example.com",
            "type": "verify",
            "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )

    with pytest.raises(EmailTokenError):
        verify_email_token(token, "verify")


def test_verify_email_token_wrong_type():
    token = create_email_token("user@example.com", "reset", 10)

    with pytest.raises(EmailTokenError):
        verify_email_token(token, "verify")


@pytest.mark.anyio("asyncio")
async def test_verify_email_is_idempotent(auth_client, monkeypatch):
    email = _unique_email("verify")
    token = create_email_token(email, "verify", 15)
    confirmed_at = datetime.now(timezone.utc)
    state = {
        "user": {
            "id": "user-123",
            "email": email,
            "email_confirmed_at": None,
            "confirmed_at": None,
        }
    }

    async def fake_get_user_by_email(requested_email: str):
        assert requested_email == email
        return dict(state["user"])

    async def fake_get_user(user_id: str):
        assert user_id == "user-123"
        return dict(state["user"])

    async def fake_confirm_user_email(user_id: str):
        assert user_id == "user-123"
        if state["user"]["email_confirmed_at"] is None:
            state["user"]["email_confirmed_at"] = confirmed_at
            state["user"]["confirmed_at"] = confirmed_at
        return dict(state["user"])

    monkeypatch.setattr(
        "app.services.email_verification.repositories.get_user_by_email",
        fake_get_user_by_email,
    )
    monkeypatch.setattr(
        "app.services.email_verification.supabase_auth.get_user",
        fake_get_user,
    )
    monkeypatch.setattr(
        "app.services.email_verification.supabase_auth.confirm_user_email",
        fake_confirm_user_email,
    )

    async def fake_sync_onboarding_state(user_id: str):
        return user_id

    monkeypatch.setattr(
        "app.services.email_verification.sync_onboarding_state",
        fake_sync_onboarding_state,
    )

    first_verify = await auth_client.get(
        "/auth/verify-email",
        params={"token": token},
    )
    assert first_verify.status_code == 200, first_verify.text
    assert first_verify.json() == {"status": "verified"}

    second_verify = await auth_client.get(
        "/auth/verify-email",
        params={"token": token},
    )
    assert second_verify.status_code == 200, second_verify.text
    assert second_verify.json() == {"status": "already_verified"}
    assert state["user"]["email_confirmed_at"] is confirmed_at
    assert state["user"]["confirmed_at"] is confirmed_at


@pytest.mark.anyio("asyncio")
async def test_reset_password_flow(auth_client, monkeypatch):
    email = _unique_email("reset")
    new_password = "Changed456!"
    token = create_email_token(email, "reset", 10)
    updated_passwords: list[tuple[str, str]] = []
    revoked_users: list[str] = []

    async def fake_get_user_by_email(requested_email: str):
        assert requested_email == email
        return {"id": "user-456", "email": email}

    async def fake_update_user_password(user_id: str, password: str):
        updated_passwords.append((user_id, password))

    async def fake_revoke_refresh_tokens_for_user(user_id: str):
        revoked_users.append(user_id)

    monkeypatch.setattr(
        "app.services.email_verification.repositories.get_user_by_email",
        fake_get_user_by_email,
    )
    monkeypatch.setattr(
        "app.services.email_verification.models.update_user_password",
        fake_update_user_password,
    )
    monkeypatch.setattr(
        "app.services.email_verification.repositories.revoke_refresh_tokens_for_user",
        fake_revoke_refresh_tokens_for_user,
    )

    reset_resp = await auth_client.post(
        "/auth/reset-password",
        json={"token": token, "new_password": new_password},
    )
    assert reset_resp.status_code == 200, reset_resp.text
    assert reset_resp.json() == {"status": "password_reset"}
    assert updated_passwords == [("user-456", new_password)]
    assert revoked_users == ["user-456"]


@pytest.mark.anyio("asyncio")
async def test_send_password_reset_email_uses_canonical_renderer_and_reset_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent_payload: dict[str, object] = {}
    logo_url = "https://example.invalid/assets/loggo_clean.png"

    async def fake_send_email(**kwargs: object) -> EmailDeliveryResult:
        sent_payload.update(kwargs)
        return EmailDeliveryResult(mode="sent")

    monkeypatch.setattr(email_verification, "send_email", fake_send_email)
    monkeypatch.setattr(email_verification, "resolve_email_logo_url", lambda: logo_url)
    monkeypatch.setattr(
        email_verification.settings,
        "frontend_base_url",
        "https://example.invalid",
    )

    await email_verification.send_password_reset_email(" Reset@Example.com ")

    assert sent_payload["to_email"] == "reset@example.com"
    assert sent_payload["subject"] == "Återställ ditt Aveli-lösenord"
    assert sent_payload["required"] is True
    assert f'<img src="{logo_url}" alt="Aveli"' in str(sent_payload["html_body"])
    reset_url = _reset_url_from_text_body(str(sent_payload["text_body"]))
    parsed, fragment = _reset_fragment_from_url(reset_url)
    token = parse_qs(fragment.query)["token"][0]

    assert parsed.scheme == "https"
    assert parsed.netloc == "example.invalid"
    assert parsed.path == "/"
    assert fragment.path == "/reset-password"
    assert "/#/reset-password?token=" in reset_url
    assert verify_email_token(token, "reset") == "reset@example.com"
    assert reset_url in str(sent_payload["html_body"])


@pytest.mark.anyio("asyncio")
async def test_password_reset_email_uses_local_fallback_when_frontend_base_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent_payload: dict[str, object] = {}

    async def fake_send_email(**kwargs: object) -> EmailDeliveryResult:
        sent_payload.update(kwargs)
        return EmailDeliveryResult(mode="sent")

    monkeypatch.setattr(email_verification, "send_email", fake_send_email)
    monkeypatch.setattr(
        email_verification,
        "resolve_email_logo_url",
        lambda: "https://example.invalid/assets/loggo_clean.png",
    )
    monkeypatch.setattr(email_verification.settings, "frontend_base_url", None)

    await email_verification.send_password_reset_email("local-reset@example.com")

    reset_url = _reset_url_from_text_body(str(sent_payload["text_body"]))
    assert reset_url.startswith("http://localhost:3000/#/reset-password?token=")
    assert "https://example.invalid/reset-password" not in reset_url


def test_password_reset_url_is_hash_routed_and_encodes_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        email_verification.settings,
        "frontend_base_url",
        "https://example.invalid/",
    )

    reset_url = email_verification._build_reset_url("token with / and ?")

    assert reset_url == (
        "https://example.invalid/#/reset-password?"
        "token=token+with+%2F+and+%3F"
    )


@pytest.mark.anyio("asyncio")
async def test_forgot_password_sends_only_for_existing_user_and_stays_generic(
    auth_client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent_to: list[str] = []
    looked_up: list[str] = []

    async def fake_existing_user(email: str) -> dict[str, str]:
        looked_up.append(email)
        return {"id": "user-existing", "email": email}

    async def fake_missing_user(email: str) -> None:
        looked_up.append(email)
        return None

    async def fake_send_password_reset_email(email: str) -> None:
        sent_to.append(email)

    monkeypatch.setattr(auth_routes.models, "get_user_by_email", fake_existing_user)
    monkeypatch.setattr(
        auth_routes,
        "send_password_reset_email",
        fake_send_password_reset_email,
    )
    existing_response = await auth_client.post(
        "/auth/forgot-password",
        json={"email": " Existing@Example.com "},
    )

    monkeypatch.setattr(auth_routes.models, "get_user_by_email", fake_missing_user)
    missing_response = await auth_client.post(
        "/auth/forgot-password",
        json={"email": " Missing@Example.com "},
    )

    assert existing_response.status_code == 202
    assert missing_response.status_code == 202
    assert existing_response.json() == {"status": "ok"}
    assert missing_response.json() == existing_response.json()
    assert looked_up == ["existing@example.com", "missing@example.com"]
    assert sent_to == ["existing@example.com"]


@pytest.mark.anyio("asyncio")
async def test_forgot_password_dispatch_failure_stays_generic_and_sanitized(
    auth_client,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    raw_email = "secret-reset@example.com"
    secret_token = "secret-reset-token"

    async def fake_existing_user(email: str) -> dict[str, str]:
        assert email == raw_email
        return {"id": "user-reset", "email": raw_email}

    async def fake_send_password_reset_email(email: str) -> None:
        assert email == raw_email
        raise RuntimeError(f"token={secret_token} email={raw_email}")

    monkeypatch.setattr(auth_routes.models, "get_user_by_email", fake_existing_user)
    monkeypatch.setattr(
        auth_routes,
        "send_password_reset_email",
        fake_send_password_reset_email,
    )
    caplog.set_level(logging.WARNING, logger=auth_routes.logger.name)

    response = await auth_client.post(
        "/auth/forgot-password",
        json={"email": raw_email},
    )

    assert response.status_code == 202
    assert response.json() == {"status": "ok"}
    assert "Password reset email dispatch failed" in caplog.text
    assert "RuntimeError" in caplog.text
    assert raw_email not in caplog.text
    assert secret_token not in caplog.text
