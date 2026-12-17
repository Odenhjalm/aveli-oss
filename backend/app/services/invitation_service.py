from __future__ import annotations

import hashlib
import secrets
from typing import Any
from uuid import UUID

from ..repositories.invitations import (
    INVITATION_ATOMIC_REDEMPTION_FAILED,
    INVITATION_DELIVERY_DELIVERABLE,
    INVITATION_DELIVERY_REASON_EMAIL_FAILED,
    INVITATION_DELIVERY_REASON_EMAIL_PENDING,
    INVITATION_DELIVERY_REASON_EMAIL_SUCCEEDED,
    INVITATION_DELIVERY_REASON_PLAINTEXT_NOT_PERSISTED,
    INVITATION_DELIVERY_UNDELIVERABLE,
    INVITATION_EXPIRED,
    INVITATION_INVALID_INPUT,
    INVITATION_INVALID_MEMBERSHIP_DURATION,
    INVITATION_NO_ENTITLEMENT,
    INVITATION_NOT_FOUND,
    INVITATION_REVOKED,
    INVITATION_UNDELIVERABLE,
    InvitationRepository,
    InvitationRepositoryError,
    invitation_row_is_business_active,
)
from . import email_service

_TEACHER_DISPLAY_FALLBACK = "din l\u00e4rare"


class InvitationServiceError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def normalize_invitation_code(code: str) -> str:
    return str(code or "").strip()


def hash_invitation_code(code: str) -> str:
    normalized_code = normalize_invitation_code(code)
    return hashlib.sha256(normalized_code.encode("utf-8")).hexdigest()


def normalize_invitation_email(email: str) -> str:
    return str(email or "").strip().lower()


def generate_invitation_token() -> str:
    return secrets.token_urlsafe(32)


def _invalid_invitation_entry_state() -> dict[str, Any]:
    return {
        "valid": False,
        "expired": False,
        "redeemed": False,
        "requires_auth": False,
        "email": "",
        "teacher_display_name": "",
        "has_membership": False,
        "has_course_access": False,
    }


def _normalize_course_ids(course_ids: list[str]) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for course_id in course_ids:
        raw_course_id = str(course_id or "").strip()
        if not raw_course_id:
            raise InvitationServiceError(INVITATION_INVALID_INPUT)
        try:
            normalized_course_id = str(UUID(raw_course_id))
        except ValueError as exc:
            raise InvitationServiceError(INVITATION_INVALID_INPUT) from exc
        if normalized_course_id in seen:
            raise InvitationServiceError(INVITATION_INVALID_INPUT)
        seen.add(normalized_course_id)
        normalized.append(normalized_course_id)
    return normalized


def _membership_duration(
    *,
    free_days: int | None,
    free_months: int | None,
) -> dict[str, Any] | None:
    has_days = free_days is not None
    has_months = free_months is not None
    if has_days and has_months:
        raise InvitationServiceError(INVITATION_INVALID_MEMBERSHIP_DURATION)
    if not has_days and not has_months:
        return None

    value = free_days if has_days else free_months
    if type(value) is not int or value < 1:
        raise InvitationServiceError(INVITATION_INVALID_MEMBERSHIP_DURATION)

    return {
        "unit": "days" if has_days else "months",
        "value": value,
    }


class InvitationService:
    def __init__(self, repository: InvitationRepository | None = None) -> None:
        self.repository = repository or InvitationRepository()

    async def create_invitation(
        self,
        *,
        teacher_id: str,
        email: str,
        course_ids: list[str],
        free_days: int | None = None,
        free_months: int | None = None,
        send_email: bool = True,
    ) -> dict[str, Any]:
        normalized_teacher_id = str(teacher_id or "").strip()
        if not normalized_teacher_id:
            raise InvitationServiceError(INVITATION_INVALID_INPUT)

        normalized_email = normalize_invitation_email(email)
        if (
            not normalized_email
            or "@" not in normalized_email
            or " " in normalized_email
        ):
            raise InvitationServiceError(INVITATION_INVALID_INPUT)

        normalized_course_ids = _normalize_course_ids(course_ids)
        membership_duration = _membership_duration(
            free_days=free_days,
            free_months=free_months,
        )
        if not normalized_course_ids and membership_duration is None:
            raise InvitationServiceError(INVITATION_NO_ENTITLEMENT)

        token = generate_invitation_token()
        initial_delivery_state = INVITATION_DELIVERY_UNDELIVERABLE
        initial_delivery_reason = (
            INVITATION_DELIVERY_REASON_EMAIL_PENDING
            if send_email
            else INVITATION_DELIVERY_REASON_PLAINTEXT_NOT_PERSISTED
        )
        try:
            await self.repository.validate_invitation_course_authority(
                teacher_id=normalized_teacher_id,
                course_ids=normalized_course_ids,
            )
            invitation_id = await self.repository.create_invitation_atomic(
                teacher_id=normalized_teacher_id,
                email_normalized=normalized_email,
                token_hash=hash_invitation_code(token),
                course_ids=normalized_course_ids,
                membership_duration=membership_duration,
                delivery_state=initial_delivery_state,
                delivery_state_reason=initial_delivery_reason,
            )
        except InvitationRepositoryError as exc:
            raise InvitationServiceError(exc.code) from exc
        response = {
            "id": invitation_id,
            "status": "active",
            "email": normalized_email,
            "course_ids": normalized_course_ids,
            "membership_duration": membership_duration,
            "token": token,
            "delivery_state": initial_delivery_state,
            "delivery_state_reason": initial_delivery_reason,
        }
        if send_email:
            try:
                await email_service.send_invitation_email(
                    to_email=normalized_email,
                    token=token,
                    required=True,
                )
            except email_service.EmailServiceError as exc:
                await self._record_delivery_failure(invitation_id)
                raise InvitationServiceError(exc.code) from exc
            try:
                delivered = await self.repository.transition_invitation_delivery_state(
                    invitation_id=invitation_id,
                    next_delivery_state=INVITATION_DELIVERY_DELIVERABLE,
                    reason=INVITATION_DELIVERY_REASON_EMAIL_SUCCEEDED,
                    event_type="invitation_delivery_succeeded",
                    actor_kind="service",
                    expected_delivery_state=INVITATION_DELIVERY_UNDELIVERABLE,
                    metadata={"transport": "invitation_email"},
                )
            except InvitationRepositoryError as exc:
                raise InvitationServiceError(exc.code) from exc
            response["delivery_state"] = str(delivered.get("delivery_state") or "")
            response["delivery_state_reason"] = delivered.get("delivery_state_reason")
        return response

    async def _record_delivery_failure(self, invitation_id: str) -> None:
        try:
            await self.repository.transition_invitation_delivery_state(
                invitation_id=invitation_id,
                next_delivery_state=INVITATION_DELIVERY_UNDELIVERABLE,
                reason=INVITATION_DELIVERY_REASON_EMAIL_FAILED,
                event_type="invitation_delivery_failed",
                actor_kind="service",
                metadata={"transport": "invitation_email"},
            )
        except InvitationRepositoryError:
            return

    async def get_invitation_entry_state(self, token: str) -> dict[str, Any]:
        state, _ = await self.read_invitation_entry_context(token)
        return state

    async def read_invitation_entry_context(
        self, token: str
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Read the public projection and its identity binding in one snapshot."""
        normalized_token = normalize_invitation_code(token)
        if not normalized_token:
            return _invalid_invitation_entry_state(), None

        row = await self.repository.read_invitation_entry_by_hash(
            token_hash=hash_invitation_code(normalized_token),
        )
        if row is None:
            return _invalid_invitation_entry_state(), None

        status = str(row.get("status") or "").strip().lower()
        expired = bool(row.get("token_expired"))
        redeemed = status == "redeemed" or bool(row.get("redeemed_by_user_id"))
        has_membership = bool(row.get("membership_grant_enabled"))
        course_grants_count = int(row.get("course_grants_count") or 0)
        has_course_access = course_grants_count > 0
        has_entitlement = has_membership or has_course_access
        valid = bool(
            invitation_row_is_business_active(row)
            and not redeemed
            and has_entitlement
        )

        state = {
            "valid": valid,
            "expired": expired,
            "redeemed": redeemed,
            "requires_auth": valid and not redeemed,
            "email": str(row.get("recipient_email_normalized") or ""),
            "teacher_display_name": _teacher_display_name_from_entry(row),
            "has_membership": has_membership,
            "has_course_access": has_course_access,
        }
        return state, row

    async def resolve_activation_recipient_email(self, token: str) -> str:
        normalized_token = normalize_invitation_code(token)
        if not normalized_token:
            raise InvitationServiceError(INVITATION_NOT_FOUND)

        row = await self.repository.read_invitation_entry_by_hash(
            token_hash=hash_invitation_code(normalized_token),
        )
        if row is None:
            raise InvitationServiceError(INVITATION_NOT_FOUND)

        status = str(row.get("status") or "").strip().lower()
        expired = bool(row.get("token_expired"))
        has_membership = bool(row.get("membership_grant_enabled"))
        course_grants_count = int(row.get("course_grants_count") or 0)
        has_entitlement = has_membership or course_grants_count > 0
        if not has_entitlement:
            raise InvitationServiceError(INVITATION_NO_ENTITLEMENT)

        if status == "redeemed" or bool(row.get("redeemed_by_user_id")):
            email = str(row.get("recipient_email_normalized") or "").strip()
            if not email:
                raise InvitationServiceError(INVITATION_ATOMIC_REDEMPTION_FAILED)
            return email

        if expired or status == "expired":
            raise InvitationServiceError(INVITATION_EXPIRED)

        if status != "active":
            raise InvitationServiceError(INVITATION_REVOKED)

        if not invitation_row_is_business_active(row):
            raise InvitationServiceError(INVITATION_UNDELIVERABLE)

        email = str(row.get("recipient_email_normalized") or "").strip()
        if not email:
            raise InvitationServiceError(INVITATION_ATOMIC_REDEMPTION_FAILED)
        return email

    async def redeem_invitation(
        self,
        *,
        code: str,
        user_id: str,
        email: str,
    ) -> dict[str, Any]:
        normalized_code = normalize_invitation_code(code)
        if not normalized_code:
            raise InvitationServiceError(INVITATION_NOT_FOUND)

        try:
            return await self.repository.redeem_invitation_atomic(
                user_id=user_id,
                user_email=email,
                code_hash=hash_invitation_code(normalized_code),
            )
        except InvitationRepositoryError as exc:
            raise InvitationServiceError(exc.code) from exc
        except Exception as exc:
            raise InvitationServiceError(INVITATION_ATOMIC_REDEMPTION_FAILED) from exc


invitation_service = InvitationService()


def _teacher_display_name_from_entry(row: dict[str, Any]) -> str:
    raw_display_name = str(row.get("teacher_display_name") or "").strip()
    if raw_display_name:
        return raw_display_name
    return _TEACHER_DISPLAY_FALLBACK
