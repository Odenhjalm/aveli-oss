from __future__ import annotations

import secrets
import string
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping
from uuid import UUID

from .. import models
from ..repositories import auth as auth_repo
from ..repositories import auth_subjects as auth_subjects_repo
from ..repositories import e2e_trace_operator_authorities as operator_repo
from ..repositories import memberships as memberships_repo
from ..utils.membership_status import is_membership_row_active
from . import membership_grant_service

TRACE_OPERATOR_SCOPE = "e2e_trace_management"
_TRACE_OPERATOR_DISPLAY_NAME = "Aveli E2E Trace Operator"
_TRACE_OPERATOR_MEMBERSHIP_SOURCE = "coupon"
_TRACE_OPERATOR_MEMBERSHIP_GRANT_STEP = "e2e_trace_operator_membership_grant_applied"
_TRACE_OPERATOR_MEMBERSHIP_CLEANUP_STEP = (
    "e2e_trace_operator_membership_cleanup_expired"
)
_TRACE_OPERATOR_AUTHORITY_DURATION = timedelta(hours=2)
_ALPHABET = string.ascii_letters + string.digits


class TraceOperatorAuthorityError(RuntimeError):
    pass


class TraceOperatorAuthorityInactiveError(TraceOperatorAuthorityError):
    pass


def _new_password() -> str:
    body = "".join(secrets.choice(_ALPHABET) for _ in range(24))
    return f"Aa1!{body}"


def _new_operator_key() -> str:
    return f"trace-operator-{secrets.token_hex(8)}"


def _default_email(operator_key: str) -> str:
    return f"{operator_key}@operator.example.invalid"


def _parse_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _authority_is_active(
    authority: Mapping[str, Any] | None,
    *,
    trace_run_id: str | UUID | None = None,
    now: datetime | None = None,
) -> bool:
    if authority is None:
        return False
    if str(authority.get("scope") or "").strip().lower() != TRACE_OPERATOR_SCOPE:
        return False
    if str(authority.get("status") or "").strip().lower() != "active":
        return False
    if authority.get("revoked_at") is not None:
        return False
    expires_at = _parse_datetime(authority.get("expires_at"))
    if expires_at is None:
        return False
    if expires_at <= (now or datetime.now(timezone.utc)):
        return False
    if trace_run_id is not None:
        bound_trace_run_id = str(authority.get("bound_trace_run_id") or "").strip()
        if not bound_trace_run_id or bound_trace_run_id != str(trace_run_id):
            return False
    return True


async def _subject_has_app_entry_eligibility(user_id: str | UUID) -> bool:
    auth_subject = await auth_subjects_repo.get_auth_subject(user_id)
    if auth_subject is None:
        return False
    onboarding_completed = (
        str(auth_subject.get("onboarding_state") or "").strip().lower() == "completed"
    )
    if not onboarding_completed:
        return False
    membership = await memberships_repo.get_membership(str(user_id))
    return is_membership_row_active(membership)


async def _complete_operator_onboarding(user_id: str) -> dict[str, Any]:
    auth_subject = await auth_subjects_repo.get_auth_subject(user_id)
    if auth_subject is None:
        raise TraceOperatorAuthorityError("trace operator auth subject missing")
    previous_state = str(auth_subject.get("onboarding_state") or "").strip().lower()
    profile_step_state: str | None = None
    if previous_state == "incomplete":
        profile_step = await auth_subjects_repo.mark_create_profile_step_complete(
            user_id
        )
        if profile_step is None:
            raise TraceOperatorAuthorityError(
                "trace operator profile step did not complete"
            )
        profile_step_state = str(profile_step.get("onboarding_state") or "")
    elif previous_state == "welcome_pending":
        profile_step_state = previous_state
    elif previous_state == "completed":
        return {
            "previous_onboarding_state": previous_state,
            "profile_step_state": previous_state,
            "current_onboarding_state": previous_state,
        }
    else:
        raise TraceOperatorAuthorityError("trace operator onboarding state is invalid")

    completed = await auth_subjects_repo.mark_onboarding_complete(user_id)
    if completed is None:
        raise TraceOperatorAuthorityError("trace operator onboarding did not complete")
    return {
        "previous_onboarding_state": previous_state,
        "profile_step_state": profile_step_state,
        "current_onboarding_state": str(completed.get("onboarding_state") or ""),
    }


async def create_temporary_trace_operator(
    *,
    trace_owner: str,
    environment: str,
    granted_by_user_id: str | None,
    synthetic_email: str | None = None,
    expires_at: datetime | None = None,
    allow_self_granted_authority: bool = False,
) -> dict[str, Any]:
    operator_key = _new_operator_key()
    email = (synthetic_email or _default_email(operator_key)).strip().lower()
    password = _new_password()
    resolved_expires_at = expires_at or (
        datetime.now(timezone.utc) + _TRACE_OPERATOR_AUTHORITY_DURATION
    )
    if resolved_expires_at <= datetime.now(timezone.utc):
        raise TraceOperatorAuthorityError(
            "trace operator authority must expire in future"
        )
    synthetic_user_id = await models.create_synthetic_trace_user(
        email=email,
        password=password,
        display_name=_TRACE_OPERATOR_DISPLAY_NAME,
        trace_key=operator_key,
        trace_owner=trace_owner,
    )
    onboarding = await _complete_operator_onboarding(synthetic_user_id)
    effective_at = datetime.now(timezone.utc)
    membership = await membership_grant_service.grant_non_purchase_membership(
        user_id=synthetic_user_id,
        source=_TRACE_OPERATOR_MEMBERSHIP_SOURCE,
        effective_at=effective_at,
        expires_at=resolved_expires_at,
        # Treat the operator's fixed end date as an access limit.
        preserve_period=True,
        audit_step=_TRACE_OPERATOR_MEMBERSHIP_GRANT_STEP,
        audit_info={
            "trace_owner": trace_owner,
            "environment": environment,
            "operator_key": operator_key,
        },
    )
    membership_id = str(membership.get("membership_id") or "").strip()
    if not membership_id:
        raise TraceOperatorAuthorityError("trace operator membership grant missing id")
    if granted_by_user_id is None and not allow_self_granted_authority:
        raise TraceOperatorAuthorityError(
            "trace operator grantor is required unless self-grant is explicit"
        )
    resolved_granted_by_user_id = granted_by_user_id or synthetic_user_id
    authority = await grant_temporary_trace_operator_authority(
        user_id=synthetic_user_id,
        trace_owner=trace_owner,
        environment=environment,
        granted_by_user_id=resolved_granted_by_user_id,
        expires_at=resolved_expires_at,
        synthetic_identity=True,
        membership_id=membership_id,
    )
    return {
        "authority": authority,
        "synthetic_user_id": synthetic_user_id,
        "synthetic_email": email,
        "synthetic_password_once": password,
        "onboarding": onboarding,
        "membership": membership,
    }


async def grant_temporary_trace_operator_authority(
    *,
    user_id: str | UUID,
    trace_owner: str,
    environment: str,
    granted_by_user_id: str | UUID,
    expires_at: datetime,
    synthetic_identity: bool = False,
    membership_id: str | UUID | None = None,
) -> dict[str, Any]:
    if not await _subject_has_app_entry_eligibility(user_id):
        raise TraceOperatorAuthorityError(
            "trace operator must have canonical app-entry"
        )
    authority = await operator_repo.grant_operator_authority(
        user_id=user_id,
        trace_owner=trace_owner,
        environment=environment,
        expires_at=expires_at,
        granted_by_user_id=granted_by_user_id,
        scope=TRACE_OPERATOR_SCOPE,
        synthetic_identity=synthetic_identity,
        membership_id=membership_id,
    )
    await auth_repo.insert_auth_event(
        actor_user_id=granted_by_user_id,
        subject_user_id=user_id,
        event_type="temporary_operator_authority_granted",
        metadata={
            "authority_id": str(authority["id"]),
            "trace_owner": str(authority["trace_owner"]),
            "environment": str(authority["environment"]),
            "scope": TRACE_OPERATOR_SCOPE,
            "expires_at": authority["expires_at"].isoformat()
            if isinstance(authority.get("expires_at"), datetime)
            else str(authority.get("expires_at") or ""),
        },
    )
    return authority


async def get_active_trace_operator_authority(
    user_id: str | UUID,
) -> dict[str, Any] | None:
    authority = await operator_repo.get_active_operator_authority_for_user(
        user_id,
        scope=TRACE_OPERATOR_SCOPE,
    )
    return authority if _authority_is_active(authority) else None


async def read_operator_authority(
    authority_id: str | UUID,
) -> dict[str, Any] | None:
    return await operator_repo.get_operator_authority(authority_id)


async def verify_operator_authority_can_create_trace(
    *,
    authority_id: str | UUID,
    actor_user_id: str | UUID,
    trace_owner: str,
    environment: str,
) -> dict[str, Any]:
    authority = await operator_repo.get_operator_authority(authority_id)
    if authority is None or not _authority_is_active(authority):
        raise TraceOperatorAuthorityInactiveError("trace operator authority is inactive")
    if str(authority.get("user_id")) != str(actor_user_id):
        raise TraceOperatorAuthorityInactiveError("trace operator identity mismatch")
    if str(authority.get("trace_owner") or "") != str(trace_owner):
        raise TraceOperatorAuthorityInactiveError("trace operator owner mismatch")
    if str(authority.get("environment") or "") != str(environment):
        raise TraceOperatorAuthorityInactiveError("trace operator environment mismatch")
    if str(authority.get("bound_trace_run_id") or "").strip():
        raise TraceOperatorAuthorityInactiveError("trace operator already bound")
    return authority


async def bind_operator_authority_to_trace(
    *,
    authority_id: str | UUID,
    actor_user_id: str | UUID,
    trace_run_id: str | UUID,
    trace_owner: str,
    environment: str,
) -> dict[str, Any]:
    authority = await operator_repo.get_operator_authority(authority_id)
    if authority is None or not _authority_is_active(authority):
        raise TraceOperatorAuthorityInactiveError(
            "trace operator authority is inactive"
        )
    if str(authority.get("user_id")) != str(actor_user_id):
        raise TraceOperatorAuthorityInactiveError("trace operator identity mismatch")
    if str(authority.get("trace_owner") or "") != str(trace_owner):
        raise TraceOperatorAuthorityInactiveError("trace operator owner mismatch")
    if str(authority.get("environment") or "") != str(environment):
        raise TraceOperatorAuthorityInactiveError("trace operator environment mismatch")
    bound = await operator_repo.bind_operator_authority_to_trace(
        authority_id=authority_id,
        trace_run_id=trace_run_id,
    )
    if bound is None or not _authority_is_active(bound, trace_run_id=trace_run_id):
        raise TraceOperatorAuthorityInactiveError("trace operator bind failed")
    return bound


async def operator_authority_can_access_trace(
    *,
    authority_id: str | UUID,
    trace_run_id: str | UUID,
) -> bool:
    authority = await operator_repo.get_operator_authority(authority_id)
    return _authority_is_active(authority, trace_run_id=trace_run_id)


async def revoke_operator_authority(
    *,
    authority_id: str | UUID,
    actor_user_id: str | UUID,
    reason: str,
) -> dict[str, Any] | None:
    before = await operator_repo.get_operator_authority(authority_id)
    if before is None:
        return None
    revoked = await operator_repo.revoke_operator_authority(authority_id)
    if revoked is None:
        return None
    await auth_repo.revoke_refresh_tokens_for_user(str(revoked["user_id"]))
    await auth_repo.insert_auth_event(
        actor_user_id=actor_user_id,
        subject_user_id=str(revoked["user_id"]),
        event_type="temporary_operator_authority_revoked",
        metadata={
            "authority_id": str(revoked["id"]),
            "reason": reason,
            "bound_trace_run_id": str(revoked.get("bound_trace_run_id") or ""),
            "scope": TRACE_OPERATOR_SCOPE,
        },
    )
    return revoked


async def cleanup_synthetic_operator_app_entry(
    authority: Mapping[str, Any],
    *,
    reason: str,
) -> dict[str, Any]:
    if not bool(authority.get("synthetic_identity")):
        return {
            "synthetic_identity": False,
            "membership_expired": False,
            "disabled": False,
        }
    user_id = str(authority.get("user_id") or "").strip()
    membership_id = str(authority.get("membership_id") or "").strip()
    membership_expired = False
    if user_id and membership_id:
        existing = await memberships_repo.get_membership(user_id)
        if existing is not None and is_membership_row_active(existing):
            await membership_grant_service.expire_membership_for_trace_cleanup(
                user_id=user_id,
                membership_id=membership_id,
                audit_step=_TRACE_OPERATOR_MEMBERSHIP_CLEANUP_STEP,
                audit_info={
                    "authority_id": str(authority.get("id") or ""),
                    "reason": reason,
                },
            )
        refreshed = await memberships_repo.get_membership(user_id)
        membership_expired = not is_membership_row_active(refreshed)
    disabled = False
    if user_id:
        try:
            await models.disable_synthetic_trace_user(
                user_id,
                trace_key=str(authority.get("id") or ""),
                reason=reason,
            )
            disabled = True
        except Exception:
            disabled = False
    return {
        "synthetic_identity": True,
        "membership_expired": membership_expired,
        "disabled": disabled,
    }


async def verify_operator_authority_inactive(authority_id: str | UUID) -> bool:
    authority = await operator_repo.get_operator_authority(authority_id)
    return not _authority_is_active(authority)


__all__ = [
    "TRACE_OPERATOR_SCOPE",
    "TraceOperatorAuthorityError",
    "TraceOperatorAuthorityInactiveError",
    "bind_operator_authority_to_trace",
    "cleanup_synthetic_operator_app_entry",
    "create_temporary_trace_operator",
    "get_active_trace_operator_authority",
    "grant_temporary_trace_operator_authority",
    "operator_authority_can_access_trace",
    "read_operator_authority",
    "revoke_operator_authority",
    "verify_operator_authority_can_create_trace",
    "verify_operator_authority_inactive",
]
