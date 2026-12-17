from __future__ import annotations

from urllib.parse import quote, urlencode

from .. import models, repositories
from ..config import settings
from . import supabase_auth
from .onboarding_state import sync_onboarding_state
from .email_renderer import render_password_reset_email
from .email_service import resolve_email_logo_url, send_email
from .email_templates import render_template
from .email_tokens import (
    EmailTokenError,
    create_email_token,
    verify_email_token,
    verify_email_token_claims,
)

_VERIFY_TOKEN_EXPIRY_MINUTES = 15
_RESET_TOKEN_EXPIRY_MINUTES = 10
_VERIFY_EMAIL_SUBJECT = "Verifiera ditt Aveli-konto"
_DEFAULT_FRONTEND_BASE_URL = "http://localhost:3000"


class InvalidEmailVerificationTokenError(ValueError):
    pass


class InvalidPasswordResetTokenError(ValueError):
    pass


async def send_verification_email(email: str) -> None:
    normalized_email = email.strip().lower()
    token = create_email_token(
        normalized_email,
        token_type="verify",
        expires_minutes=_VERIFY_TOKEN_EXPIRY_MINUTES,
    )
    verify_url = _build_verify_url(token)
    html_body = render_template("verify_email.html", verify_url=verify_url)
    text_body = f"Verifiera ditt Aveli-konto: {verify_url}"

    await send_email(
        to_email=normalized_email,
        purpose="account_security",
        subject=_VERIFY_EMAIL_SUBJECT,
        text_body=text_body,
        html_body=html_body,
    )


async def verify_email_token_and_mark_user(token: str) -> dict[str, str]:
    email = _verify_token(token, expected_type="verify", error_type=InvalidEmailVerificationTokenError)

    user = await repositories.get_user_by_email(email)
    if not user:
        raise InvalidEmailVerificationTokenError("invalid_or_expired_token")

    try:
        auth_user = await supabase_auth.get_user(str(user["id"]))
    except supabase_auth.SupabaseAuthError as exc:
        raise InvalidEmailVerificationTokenError("invalid_or_expired_token") from exc

    if _is_user_verified(auth_user):
        await sync_onboarding_state(str(user["id"]))
        return {"status": "already_verified", "email": email}

    try:
        updated = await supabase_auth.confirm_user_email(str(user["id"]))
    except supabase_auth.SupabaseAuthError as exc:
        raise InvalidEmailVerificationTokenError("invalid_or_expired_token") from exc
    if not updated:
        raise InvalidEmailVerificationTokenError("invalid_or_expired_token")

    await sync_onboarding_state(str(user["id"]))

    return {"status": "verified", "email": email}


async def send_password_reset_email(
    email: str, *, invitation_token: str | None = None, recipient_user_id: str | None = None
) -> None:
    normalized_email = email.strip().lower()
    token = create_email_token(
        normalized_email,
        token_type="reset",
        expires_minutes=_RESET_TOKEN_EXPIRY_MINUTES,
        **(
            {"invitation_token": invitation_token, "recipient_user_id": recipient_user_id}
            if invitation_token is not None else {}
        ),
    )
    reset_url = _build_reset_url(token)
    rendered_email = render_password_reset_email(
        reset_url=reset_url,
        logo_url=resolve_email_logo_url(),
    )

    await send_email(
        to_email=normalized_email,
        purpose="account_security",
        subject=rendered_email.subject,
        text_body=rendered_email.text_body,
        html_body=rendered_email.html_body,
        required=True,
    )


async def reset_password_with_token(token: str, new_password: str) -> dict[str, str]:
    try:
        claims = verify_email_token_claims(token, expected_type="reset")
    except EmailTokenError as exc:
        raise InvalidPasswordResetTokenError("invalid_or_expired_token") from exc
    email = str(claims["email"])

    user = await repositories.get_user_by_email(email)
    if not user:
        raise InvalidPasswordResetTokenError("invalid_or_expired_token")

    if claims.get("recipient_user_id") and str(user["id"]) != claims["recipient_user_id"]:
        raise InvalidPasswordResetTokenError("invalid_or_expired_token")

    result = {"status": "password_reset", "email": email}
    invitation_token = claims.get("invitation_token")
    if invitation_token:
        from .invitation_service import InvitationServiceError, invitation_service

        try:
            recipient_email = await invitation_service.resolve_activation_recipient_email(
                str(invitation_token)
            )
        except InvitationServiceError:
            recipient_email = None
        if recipient_email == email:
            result["invitation_entry_path"] = "/invite/" + quote(
                str(invitation_token), safe=""
            )
    await models.update_user_password(user["id"], new_password)
    await repositories.revoke_refresh_tokens_for_user(user["id"])
    return result


def _verify_token(
    token: str,
    *,
    expected_type: str,
    error_type: type[ValueError],
) -> str:
    try:
        return verify_email_token(token, expected_type=expected_type)
    except EmailTokenError as exc:
        raise error_type("invalid_or_expired_token") from exc


def _is_user_verified(user: dict[str, object]) -> bool:
    return bool(user.get("email_confirmed_at") or user.get("confirmed_at"))


def _build_verify_url(token: str) -> str:
    return _build_frontend_url("/verify", token)


def _build_reset_url(token: str) -> str:
    return _build_frontend_url("/reset-password", token, hash_route=True)


def _build_frontend_url(path: str, token: str, *, hash_route: bool = False) -> str:
    base_url = (settings.frontend_base_url or _DEFAULT_FRONTEND_BASE_URL).rstrip("/")
    normalized_path = path if path.startswith("/") else f"/{path}"
    query = urlencode({"token": token})
    if hash_route:
        return f"{base_url}/#{normalized_path}?{query}"
    return f"{base_url}{normalized_path}?{query}"
