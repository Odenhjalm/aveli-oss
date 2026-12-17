from __future__ import annotations

from typing import Any

from .. import models
from ..repositories.invitations import (
    INVITATION_ALREADY_REDEEMED_BY_DIFFERENT_USER,
    INVITATION_ATOMIC_REDEMPTION_FAILED,
    INVITATION_EMAIL_MISMATCH,
    INVITATION_EXPIRED,
    INVITATION_REVOKED,
    INVITATION_UNDELIVERABLE,
    InvitationRepositoryError,
)
from . import supabase_auth
from .invitation_service import InvitationServiceError, invitation_service

INVITATION_PASSWORD_REQUIRED = "INVITATION_PASSWORD_REQUIRED"
INVITATION_INVALID_PASSWORD = "INVITATION_INVALID_PASSWORD"
INVITATION_EMAIL_CONFIRMATION_REQUIRED = "INVITATION_EMAIL_CONFIRMATION_REQUIRED"
INVITATION_IDENTITY_CONFLICT = "INVITATION_IDENTITY_CONFLICT"


def _email(value: object) -> str:
    return str(value or "").strip().lower()


class InvitationActivationService:
    async def list_pending(self, current_user: dict[str, Any]) -> dict[str, Any]:
        rows = await invitation_service.repository.list_pending_for_user(
            user_id=str(current_user["id"]), email=_email(current_user.get("email"))
        )
        return {"invitations": rows}

    async def accept_pending(
        self, *, invitation_id: str, current_user: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            return await invitation_service.repository.redeem_invitation_id_atomic(
                invitation_id=invitation_id,
                user_id=str(current_user["id"]),
                user_email=_email(current_user.get("email")),
            )
        except InvitationRepositoryError as exc:
            raise InvitationServiceError(exc.code) from exc

    async def read_entry(
        self, *, token: str, current_user: dict[str, Any] | None
    ) -> dict[str, Any]:
        entry, row = await invitation_service.read_invitation_entry_context(token)
        result = {
            **entry,
            "next_action": "unavailable",
            "password_reset_allowed": False,
            "requires_auth": False,
        }
        if row is None:
            return result

        redeemed = bool(entry["redeemed"])
        owner_id = str(row.get("redeemed_by_user_id") or "")
        if redeemed and not owner_id:
            return result
        if not redeemed and not entry["valid"]:
            if entry["expired"]:
                result["next_action"] = "expired"
            return result

        recipient_email = _email(entry["email"])
        if not recipient_email:
            return result
        if current_user is not None:
            if _email(current_user.get("email")) != recipient_email or (
                redeemed and str(current_user.get("id") or "") != owner_id
            ):
                result["next_action"] = "account_mismatch"
                return result
            result["next_action"] = "continue"
            return result

        existing_user = await models.get_user_by_email(recipient_email)
        if redeemed and existing_user is not None and str(existing_user["id"]) != owner_id:
            # A reused email cannot recover the former subject's completed grant.
            return result
        result["requires_auth"] = True
        result["next_action"] = (
            "authenticate" if redeemed or existing_user is not None else "create_password"
        )
        result["password_reset_allowed"] = existing_user is not None
        return result

    async def resolve_identity(
        self,
        *,
        token: str,
        locked_recipient_email: str,
        password: str | None,
        current_user: dict[str, Any] | None,
    ) -> tuple[str, str]:
        """Resolve credential proof without applying entitlements or changing accounts."""
        entry, row = await invitation_service.read_invitation_entry_context(token)
        if row is None or _email(entry["email"]) != locked_recipient_email:
            raise InvitationServiceError(INVITATION_ATOMIC_REDEMPTION_FAILED)
        redeemed = bool(entry["redeemed"])
        owner_id = str(row.get("redeemed_by_user_id") or "")
        if redeemed and not owner_id:
            raise InvitationServiceError(INVITATION_ATOMIC_REDEMPTION_FAILED)
        if not redeemed and not entry["valid"]:
            if entry["expired"]:
                raise InvitationServiceError(INVITATION_EXPIRED)
            if str(row.get("status") or "").lower() != "active":
                raise InvitationServiceError(INVITATION_REVOKED)
            raise InvitationServiceError(INVITATION_UNDELIVERABLE)

        if current_user is not None:
            if _email(current_user.get("email")) != locked_recipient_email:
                raise InvitationServiceError(INVITATION_EMAIL_MISMATCH)
            user_id = str(current_user.get("id") or "")
            if not user_id:
                raise InvitationServiceError(INVITATION_IDENTITY_CONFLICT)
            self._assert_redeemed_owner(user_id, owner_id)
            return user_id, "existing_session"

        if not password:
            raise InvitationServiceError(INVITATION_PASSWORD_REQUIRED)

        existing_user = await models.get_user_by_email(locked_recipient_email)
        if existing_user is not None or redeemed:
            user_id = str(
                await models.authenticate_user(locked_recipient_email, password)
            )
            if existing_user is not None and str(existing_user["id"]) != user_id:
                raise InvitationServiceError(INVITATION_IDENTITY_CONFLICT)
            self._assert_redeemed_owner(user_id, owner_id)
            return user_id, "existing"

        try:
            user_id = str(await models.create_user(locked_recipient_email, password))
            return user_id, "created"
        except supabase_auth.SupabaseAuthConflictError:
            # A signup on another device may have won after the read above.
            user_id = str(
                await models.authenticate_user(locked_recipient_email, password)
            )
            return user_id, "existing"

    @staticmethod
    def _assert_redeemed_owner(user_id: str, owner_id: str) -> None:
        if owner_id and user_id != owner_id:
            raise InvitationServiceError(
                INVITATION_ALREADY_REDEEMED_BY_DIFFERENT_USER
            )


invitation_activation_service = InvitationActivationService()
