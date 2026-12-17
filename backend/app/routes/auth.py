import logging
import time
from collections import defaultdict, deque
from typing import Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from jose import JWTError

from ..auth import (
    CurrentUser,
    _normalized_subject_role,
    _validated_active_deletion_state,
    _validated_onboarding_state,
    create_access_token,
    create_refresh_token,
    decode_jwt,
    is_token_expired,
)
from ..repositories import auth_subjects as auth_subjects_repo
from ..invitation_auth import OptionalInvitationCurrentUser
from ..repositories.invitations import (
    INVITATION_ALREADY_REDEEMED_BY_DIFFERENT_USER,
    INVITATION_ATOMIC_REDEMPTION_FAILED,
    INVITATION_CHECKOUT_RECONCILIATION_REQUIRED,
    INVITATION_COURSE_NOT_ALLOWED,
    INVITATION_EMAIL_MISMATCH,
    INVITATION_EXISTING_MEMBERSHIP_CONFLICT,
    INVITATION_EXPIRED,
    INVITATION_NO_ENTITLEMENT,
    INVITATION_NOT_FOUND,
    INVITATION_REVOKED,
    INVITATION_UNDELIVERABLE,
)
from .. import models, schemas
from ..services.email_verification import (
    InvalidPasswordResetTokenError,
    reset_password_with_token,
    send_password_reset_email,
)
from ..services import onboarding_welcome_page_projection_service, supabase_auth
from ..services import auth_session_recovery
from ..services import badge_projection_service, profile_notice_presentation_service
from ..services import onboarding_diagnostics
from ..schemas.invitations import PendingInvitationsResponse
from ..services.invitation_activation_service import (
    INVITATION_EMAIL_CONFIRMATION_REQUIRED,
    INVITATION_IDENTITY_CONFLICT,
    INVITATION_INVALID_PASSWORD,
    INVITATION_PASSWORD_REQUIRED,
    invitation_activation_service,
)
from ..services.invitation_service import (
    InvitationServiceError,
    hash_invitation_code,
    invitation_service,
)

logger = logging.getLogger(__name__)

_ONBOARDING_CONFLICT_PATHS = frozenset(
    {
        "/auth/onboarding/create-profile",
        "/auth/onboarding/complete",
    }
)
_ONBOARDING_CONFLICT_FALLBACK_DETAIL = "Onboarding kunde inte fortsätta."


_SUPABASE_RATE_LIMIT_ERROR_CODES = frozenset(
    {
        "over_email_send_rate_limit",
        "rate_limited",
        "too_many_requests",
    }
)
_SUPABASE_RATE_LIMIT_MESSAGE_MARKERS = (
    "rate limit",
    "too many requests",
)
_INVITATION_ACTIVATION_ERROR_STATUS = {
    INVITATION_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    INVITATION_EXPIRED: status.HTTP_410_GONE,
    INVITATION_REVOKED: status.HTTP_410_GONE,
    INVITATION_UNDELIVERABLE: status.HTTP_410_GONE,
    INVITATION_EMAIL_MISMATCH: status.HTTP_403_FORBIDDEN,
    INVITATION_ALREADY_REDEEMED_BY_DIFFERENT_USER: status.HTTP_409_CONFLICT,
    INVITATION_NO_ENTITLEMENT: status.HTTP_409_CONFLICT,
    INVITATION_EXISTING_MEMBERSHIP_CONFLICT: status.HTTP_409_CONFLICT,
    INVITATION_CHECKOUT_RECONCILIATION_REQUIRED: status.HTTP_409_CONFLICT,
    INVITATION_COURSE_NOT_ALLOWED: status.HTTP_409_CONFLICT,
    INVITATION_ATOMIC_REDEMPTION_FAILED: status.HTTP_409_CONFLICT,
    INVITATION_PASSWORD_REQUIRED: status.HTTP_422_UNPROCESSABLE_ENTITY,
    INVITATION_INVALID_PASSWORD: status.HTTP_422_UNPROCESSABLE_ENTITY,
    INVITATION_EMAIL_CONFIRMATION_REQUIRED: status.HTTP_409_CONFLICT,
    INVITATION_IDENTITY_CONFLICT: status.HTTP_409_CONFLICT,
}


def _is_supabase_signup_rate_limit(exc: supabase_auth.SupabaseAuthError) -> bool:
    if exc.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
        return True

    error_code = (exc.error_code or "").strip().lower()
    if error_code in _SUPABASE_RATE_LIMIT_ERROR_CODES:
        return True

    message = str(exc).strip().lower()
    return any(marker in message for marker in _SUPABASE_RATE_LIMIT_MESSAGE_MARKERS)


def _raise_invitation_activation_error(exc: InvitationServiceError) -> None:
    raise HTTPException(
        status_code=_INVITATION_ACTIVATION_ERROR_STATUS.get(
            exc.code,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        ),
        detail={"code": exc.code},
    )


class _OnboardingConflictDetailRoute(APIRoute):
    def get_route_handler(self):
        original_route_handler = super().get_route_handler()

        async def route_handler(request: Request):
            try:
                return await original_route_handler(request)
            except HTTPException as exc:
                if (
                    exc.status_code == status.HTTP_409_CONFLICT
                    and request.url.path in _ONBOARDING_CONFLICT_PATHS
                ):
                    detail = (
                        exc.detail
                        if isinstance(exc.detail, str) and exc.detail.strip()
                        else _ONBOARDING_CONFLICT_FALLBACK_DETAIL
                    )
                    return JSONResponse(
                        status_code=exc.status_code,
                        content={"detail": detail},
                        headers=exc.headers,
                    )
                raise

        return route_handler


router = APIRouter(
    tags=["auth"],
    route_class=_OnboardingConflictDetailRoute,
)

_RATE_LIMIT_WINDOW_SECONDS = 60
_RATE_LIMIT_MAX_ATTEMPTS = 5
_login_attempts: defaultdict[str, deque[float]] = defaultdict(deque)
_INVITATION_AUTH_EVENT_TYPES = frozenset(
    {
        "invitation_activation_success",
        "invitation_activation_failed",
    }
)
_CANONICAL_AUTH_EVENT_TYPES = frozenset(
    {
        "admin_bootstrap_consumed",
        "onboarding_completed",
        "teacher_role_granted",
        "teacher_role_revoked",
        "temporary_operator_authority_granted",
        "temporary_operator_authority_revoked",
        "account_deletion_requested",
        "account_deletion_preflight_completed",
        "account_deletion_tombstoned",
        "account_deletion_verified",
    }
) | _INVITATION_AUTH_EVENT_TYPES


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host
    return "unknown"


def _rate_limit_key(ip: str, email: str | None) -> str:
    if email:
        return f"{ip}:{email.lower()}"
    return ip


def _enforce_login_rate_limit(request: Request, email: str | None) -> bool:
    ip = _client_ip(request)
    key = _rate_limit_key(ip, email)
    bucket = _login_attempts[key]
    now = time.monotonic()
    while bucket and now - bucket[0] > _RATE_LIMIT_WINDOW_SECONDS:
        bucket.popleft()
    if len(bucket) >= _RATE_LIMIT_MAX_ATTEMPTS:
        return False
    bucket.append(now)
    return True


def _reset_login_rate_limit(request: Request, email: str | None) -> None:
    ip = _client_ip(request)
    key = _rate_limit_key(ip, email)
    if key in _login_attempts:
        _login_attempts[key].clear()


def _normalized_email(email: str) -> str:
    return email.strip().lower()


async def _record_auth_event(
    *,
    user_id: str | None,
    email: str | None,
    event: str,
    request: Request,
    metadata: dict[str, Any] | None = None,
) -> None:
    del email, request
    if event not in _CANONICAL_AUTH_EVENT_TYPES or not user_id:
        return
    try:
        await models.record_auth_event(
            actor_user_id=user_id,
            subject_user_id=user_id,
            event_type=event,
            metadata=metadata,
        )
    except Exception:
        if event in _INVITATION_AUTH_EVENT_TYPES:
            logger.warning(
                "Invitation activation auth event persistence skipped event=%s user_id=%s",
                event,
                user_id,
                exc_info=True,
            )
            return
        raise


def _invitation_activation_event_metadata(
    *,
    token: str,
    stage: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {"activation_stage": stage}
    normalized_token = str(token or "").strip()
    if normalized_token:
        metadata["invitation_token_hash"] = hash_invitation_code(normalized_token)
    metadata.update(extra or {})
    return metadata


async def _record_invitation_activation_failure(
    *,
    user_id: str | None,
    email: str | None,
    token: str,
    request: Request,
    failure_code: str,
    stage: str,
) -> None:
    await _record_auth_event(
        user_id=user_id,
        email=email,
        event="invitation_activation_failed",
        request=request,
        metadata=_invitation_activation_event_metadata(
            token=token,
            stage=stage,
            extra={"failure_code": failure_code},
        ),
    )


async def _token_claims(user_id: str) -> dict[str, Any]:
    """Return non-authoritative convenience claims for the issued token."""
    auth_subject = await auth_subjects_repo.get_auth_subject(user_id)
    if not auth_subject:
        raise HTTPException(status_code=404, detail="subject_not_found")
    if _validated_active_deletion_state(auth_subject.get("deletion_state")) is None:
        raise HTTPException(status_code=401, detail="account_unavailable")
    role = _normalized_subject_role(auth_subject.get("role"))
    if role is None:
        raise HTTPException(status_code=500, detail="internal_error")
    onboarding_state = _validated_onboarding_state(auth_subject.get("onboarding_state"))
    if onboarding_state is None:
        raise HTTPException(status_code=500, detail="internal_error")
    return {
        "role": role,
    }


async def _complete_onboarding_at_canonical_route(
    user_id: str,
) -> dict[str, Any] | None:
    return await auth_subjects_repo.mark_onboarding_complete(user_id)


@router.post(
    "/register", response_model=schemas.Token, status_code=status.HTTP_201_CREATED
)
async def register(payload: schemas.AuthRegisterRequest, request: Request):
    if not _enforce_login_rate_limit(request, payload.email):
        await _record_auth_event(
            user_id=None,
            email=payload.email,
            event="register_rate_limited",
            request=request,
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="rate_limited",
        )

    try:
        user_id = await models.create_user(payload.email, payload.password)
    except supabase_auth.SupabaseAuthConflictError as exc:
        await _record_auth_event(
            user_id=None,
            email=payload.email,
            event="register_conflict",
            request=request,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="email_already_registered",
        ) from exc
    except supabase_auth.SupabaseAuthError as exc:
        if _is_supabase_signup_rate_limit(exc):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="rate_limited",
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="auth_provider_unavailable",
        ) from exc

    user_id_str = str(user_id)
    claims = await _token_claims(user_id_str)
    access_token = create_access_token(user_id_str, claims=claims)
    refresh_token, refresh_jti, refresh_exp = create_refresh_token(user_id_str)
    await models.register_refresh_token(
        user_id_str, refresh_token, refresh_jti, refresh_exp
    )
    await _record_auth_event(
        user_id=user_id_str,
        email=payload.email,
        event="register_success",
        request=request,
        metadata={"refresh_jti": refresh_jti},
    )
    _reset_login_rate_limit(request, payload.email)
    return schemas.Token(access_token=access_token, refresh_token=refresh_token)


@router.post("/login", response_model=schemas.Token)
async def login(payload: schemas.AuthLoginRequest, request: Request):
    if not _enforce_login_rate_limit(request, payload.email):
        await _record_auth_event(
            user_id=None,
            email=payload.email,
            event="login_rate_limited",
            request=request,
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="rate_limited",
        )

    try:
        user_id = await models.authenticate_user(payload.email, payload.password)
    except (
        supabase_auth.SupabaseAuthInvalidCredentialsError,
        supabase_auth.SupabaseAuthEmailNotConfirmedError,
    ) as exc:
        await _record_auth_event(
            user_id=None,
            email=payload.email,
            event="login_invalid_credentials",
            request=request,
        )
        raise HTTPException(status_code=401, detail="invalid_credentials") from exc
    except supabase_auth.SupabaseAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="auth_provider_unavailable",
        ) from exc

    user_id = str(user_id)
    claims = await _token_claims(user_id)
    access_token = create_access_token(user_id, claims=claims)
    refresh_token, refresh_jti, refresh_exp = create_refresh_token(user_id)
    await models.register_refresh_token(
        user_id, refresh_token, refresh_jti, refresh_exp
    )
    await _record_auth_event(
        user_id=user_id,
        email=payload.email,
        event="login_success",
        request=request,
        metadata={"refresh_jti": refresh_jti},
    )
    _reset_login_rate_limit(request, payload.email)
    return schemas.Token(access_token=access_token, refresh_token=refresh_token)


@router.get("/invitations/pending", response_model=PendingInvitationsResponse)
async def pending_invitations(current: CurrentUser):
    return await invitation_activation_service.list_pending(current)


@router.post("/invitations/{invitation_id}/accept", response_model=schemas.Token)
async def accept_pending_invitation(
    invitation_id: UUID, current: CurrentUser, request: Request
):
    user_id = str(current["id"])
    claims = await _token_claims(user_id)
    try:
        await invitation_activation_service.accept_pending(
            invitation_id=str(invitation_id), current_user=current
        )
    except InvitationServiceError as exc:
        _raise_invitation_activation_error(exc)

    access_token = create_access_token(user_id, claims=claims)
    refresh_token, refresh_jti, refresh_exp = create_refresh_token(user_id)
    await models.register_refresh_token(user_id, refresh_token, refresh_jti, refresh_exp)
    await _record_auth_event(
        user_id=user_id,
        email=current.get("email"),
        event="invitation_activation_success",
        request=request,
        metadata={
            "invitation_id": str(invitation_id),
            "activation_stage": "completed",
            "identity_resolution": "existing_session",
        },
    )
    return schemas.Token(access_token=access_token, refresh_token=refresh_token)


@router.post("/invitations/activate", response_model=schemas.Token)
async def activate_invitation(
    payload: schemas.InvitationActivationRequest,
    request: Request,
    current_user: OptionalInvitationCurrentUser,
):
    current_user_id = str(current_user.get("id")) if current_user else None
    try:
        locked_recipient_email = (
            await invitation_service.resolve_activation_recipient_email(
                payload.token,
            )
        )
    except InvitationServiceError as exc:
        await _record_invitation_activation_failure(
            user_id=current_user_id,
            email=current_user.get("email") if current_user else None,
            token=payload.token,
            request=request,
            failure_code=exc.code,
            stage="invitation_resolution",
        )
        _raise_invitation_activation_error(exc)

    if current_user is not None:
        current_email = str(current_user.get("email") or "").strip().lower()
        if current_email != locked_recipient_email:
            await _record_invitation_activation_failure(
                user_id=current_user_id,
                email=current_email,
                token=payload.token,
                request=request,
                failure_code=INVITATION_EMAIL_MISMATCH,
                stage="authenticated_identity_guard",
            )
            _raise_invitation_activation_error(
                InvitationServiceError(INVITATION_EMAIL_MISMATCH)
            )

    if current_user is None and not _enforce_login_rate_limit(
        request, locked_recipient_email
    ):
        await _record_invitation_activation_failure(
            user_id=None,
            email=locked_recipient_email,
            token=payload.token,
            request=request,
            failure_code="rate_limited",
            stage="identity_resolution",
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="rate_limited"
        )

    try:
        user_id, identity_resolution = await invitation_activation_service.resolve_identity(
            token=payload.token,
            locked_recipient_email=locked_recipient_email,
            password=payload.password,
            current_user=current_user,
        )
    except InvitationServiceError as exc:
        await _record_invitation_activation_failure(
            user_id=current_user_id,
            email=locked_recipient_email,
            token=payload.token,
            request=request,
            failure_code=exc.code,
            stage="identity_resolution",
        )
        _raise_invitation_activation_error(exc)
    except (
        supabase_auth.SupabaseAuthInvalidCredentialsError,
        supabase_auth.SupabaseAuthEmailNotConfirmedError,
    ) as exc:
        failure_code = (
            INVITATION_EMAIL_CONFIRMATION_REQUIRED
            if isinstance(exc, supabase_auth.SupabaseAuthEmailNotConfirmedError)
            else INVITATION_INVALID_PASSWORD
        )
        await _record_invitation_activation_failure(
            user_id=current_user_id,
            email=locked_recipient_email,
            token=payload.token,
            request=request,
            failure_code=failure_code,
            stage="identity_resolution",
        )
        _raise_invitation_activation_error(InvitationServiceError(failure_code))
    except supabase_auth.SupabaseAuthError as exc:
        if _is_supabase_signup_rate_limit(exc):
            await _record_invitation_activation_failure(
                user_id=current_user_id,
                email=locked_recipient_email,
                token=payload.token,
                request=request,
                failure_code="rate_limited",
                stage="identity_creation",
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="rate_limited",
            ) from exc
        await _record_invitation_activation_failure(
            user_id=current_user_id,
            email=locked_recipient_email,
            token=payload.token,
            request=request,
            failure_code="auth_provider_unavailable",
            stage="identity_creation",
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="auth_provider_unavailable",
        ) from exc

    user_id = str(user_id)
    # Validate the canonical active subject before granting any entitlement.
    claims = await _token_claims(user_id)
    try:
        await invitation_service.redeem_invitation(
            code=payload.token,
            user_id=user_id,
            email=locked_recipient_email,
        )
    except InvitationServiceError as exc:
        await _record_invitation_activation_failure(
            user_id=user_id,
            email=locked_recipient_email,
            token=payload.token,
            request=request,
            failure_code=exc.code,
            stage="redemption",
        )
        _raise_invitation_activation_error(exc)

    access_token = create_access_token(user_id, claims=claims)
    refresh_token, refresh_jti, refresh_exp = create_refresh_token(user_id)
    await models.register_refresh_token(
        user_id,
        refresh_token,
        refresh_jti,
        refresh_exp,
    )
    await _record_auth_event(
        user_id=user_id,
        email=locked_recipient_email,
        event="invitation_activation_success",
        request=request,
        metadata=_invitation_activation_event_metadata(
            token=payload.token,
            stage="completed",
            extra={
                "identity_resolution": identity_resolution,
                "refresh_jti": refresh_jti,
            },
        ),
    )
    _reset_login_rate_limit(request, locked_recipient_email)
    return schemas.Token(access_token=access_token, refresh_token=refresh_token)


async def _send_password_reset_email_safely(
    *, email: str, user_id: str | None, invitation_token: str | None = None
) -> None:
    try:
        if invitation_token is None:
            await send_password_reset_email(email)
        else:
            await send_password_reset_email(
                email, invitation_token=invitation_token, recipient_user_id=user_id
            )
    except Exception as exc:
        logger.warning(
            "Password reset email dispatch failed user_id=%s error_type=%s",
            user_id,
            type(exc).__name__,
        )


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(
    payload: schemas.AuthForgotPasswordRequest,
    background_tasks: BackgroundTasks,
):
    # Without invitation context, never reveal whether the account exists.
    normalized_email = _normalized_email(payload.email)
    invitation_token = payload.invitation_token
    if invitation_token is not None:
        try:
            recipient_email = await invitation_service.resolve_activation_recipient_email(
                invitation_token
            )
            if recipient_email != normalized_email:
                raise InvitationServiceError(INVITATION_EMAIL_MISMATCH)
        except InvitationServiceError as exc:
            _raise_invitation_activation_error(exc)
    user = await models.get_user_by_email(normalized_email)
    if user:
        background_tasks.add_task(
            _send_password_reset_email_safely,
            email=str(user.get("email") or normalized_email),
            user_id=str(user.get("id") or ""),
            **({"invitation_token": invitation_token} if invitation_token is not None else {}),
        )
    return {"status": "ok"}


@router.post("/reset-password")
async def reset_password(payload: schemas.AuthResetPasswordRequest):
    try:
        result = await reset_password_with_token(payload.token, payload.new_password)
    except InvalidPasswordResetTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="invalid_or_expired_token",
        ) from exc
    response = {"status": result["status"]}
    if result.get("invitation_entry_path"):
        response["invitation_entry_path"] = result["invitation_entry_path"]
    return response


_RECOVERY_DECISION_FIELDS: dict[str, dict[str, object]] = {
    "session_valid": {
        "authentication_state": "authenticated",
        "retry_permitted": False,
        "reauthentication_required": False,
        "next_action": "read_entry_state",
        "error_code": None,
        "clear_local_session": False,
        "reread_entry_state": True,
    },
    "session_refreshed": {
        "authentication_state": "authenticated",
        "retry_permitted": False,
        "reauthentication_required": False,
        "next_action": "read_entry_state",
        "error_code": None,
        "clear_local_session": False,
        "reread_entry_state": True,
    },
    "reauthentication_required": {
        "authentication_state": "reauthentication_required",
        "retry_permitted": False,
        "reauthentication_required": True,
        "next_action": "reauthenticate",
        "error_code": "unauthenticated",
        "clear_local_session": True,
        "reread_entry_state": False,
    },
    "session_revoked": {
        "authentication_state": "reauthentication_required",
        "retry_permitted": False,
        "reauthentication_required": True,
        "next_action": "reauthenticate",
        "error_code": "session_revoked",
        "clear_local_session": True,
        "reread_entry_state": False,
    },
    "session_expired_unrecoverable": {
        "authentication_state": "reauthentication_required",
        "retry_permitted": False,
        "reauthentication_required": True,
        "next_action": "reauthenticate",
        "error_code": "session_expired",
        "clear_local_session": True,
        "reread_entry_state": False,
    },
    "invalid_recovery_request": {
        "authentication_state": "anonymous",
        "retry_permitted": False,
        "reauthentication_required": True,
        "next_action": "reauthenticate",
        "error_code": "invalid_recovery_request",
        "clear_local_session": True,
        "reread_entry_state": False,
    },
    "provider_temporarily_unavailable": {
        "authentication_state": "unchanged",
        "retry_permitted": True,
        "reauthentication_required": False,
        "next_action": "retry_recovery",
        "error_code": "auth_provider_temporarily_unavailable",
        "clear_local_session": False,
        "reread_entry_state": False,
    },
}


def _recovery_response(
    outcome: schemas.AuthSessionRecoveryOutcome,
    *,
    access_token: str | None = None,
    refresh_token: str | None = None,
) -> schemas.AuthSessionRecoveryResponse:
    return schemas.AuthSessionRecoveryResponse(
        outcome=outcome,
        **_RECOVERY_DECISION_FIELDS[outcome],
        access_token=access_token,
        token_type="bearer" if access_token is not None else None,
        refresh_token=refresh_token,
    )


async def _recover_session_v1(
    payload: schemas.TokenRefreshRequest,
    request: Request,
) -> schemas.AuthSessionRecoveryResponse:
    access_token, malformed_transport = auth_session_recovery.bearer_access_token(
        request.headers.get("Authorization")
    )
    classification = await auth_session_recovery.classify_session_recovery(
        access_token=access_token,
        malformed_access_transport=malformed_transport,
        refresh_token=payload.refresh_token,
    )
    if classification.outcome != "session_refreshed":
        return _recovery_response(classification.outcome)

    user_id = classification.user_id
    refresh_jti = classification.refresh_jti
    current_refresh_token = classification.refresh_token
    if not user_id or not refresh_jti or not current_refresh_token:
        return _recovery_response("invalid_recovery_request")

    token_row = await models.validate_refresh_token(
        refresh_jti, current_refresh_token
    )
    if token_row is None:
        return _recovery_response("session_revoked")

    claims = await _token_claims(user_id)
    new_access_token = create_access_token(user_id, claims=claims)
    new_refresh_token, new_jti, new_exp = create_refresh_token(user_id)
    await models.register_refresh_token(
        user_id,
        new_refresh_token,
        new_jti,
        new_exp,
        rotated_from_jti=refresh_jti,
    )
    await _record_auth_event(
        user_id=user_id,
        email=None,
        event="refresh_success",
        request=request,
        metadata={"recovery_version": "auth_session_recovery.v1"},
    )
    return _recovery_response(
        "session_refreshed",
        access_token=new_access_token,
        refresh_token=new_refresh_token,
    )


@router.post(
    "/refresh",
    response_model=schemas.Token | schemas.AuthSessionRecoveryResponse,
)
async def refresh_token(payload: schemas.TokenRefreshRequest, request: Request):
    if payload.recovery_version == "auth_session_recovery.v1":
        return await _recover_session_v1(payload, request)

    assert payload.refresh_token is not None
    try:
        decoded = decode_jwt(payload.refresh_token)
        if is_token_expired(decoded):
            raise HTTPException(status_code=401, detail="refresh_token_invalid")
    except JWTError as exc:
        raise HTTPException(status_code=401, detail="refresh_token_invalid") from exc

    if decoded.get("token_type") != "refresh":
        raise HTTPException(status_code=401, detail="refresh_token_invalid")

    user_id: str | None = decoded.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="refresh_token_invalid")

    jti: str | None = decoded.get("jti")
    if not jti:
        raise HTTPException(status_code=401, detail="refresh_token_invalid")

    token_row = await models.validate_refresh_token(jti, payload.refresh_token)
    if not token_row:
        await _record_auth_event(
            user_id=user_id,
            email=None,
            event="refresh_invalid",
            request=request,
            metadata={"jti": jti},
        )
        raise HTTPException(status_code=401, detail="refresh_token_invalid")

    db_user_id = str(token_row.get("user_id")) if token_row.get("user_id") else None
    if db_user_id and db_user_id != user_id:
        await _record_auth_event(
            user_id=user_id,
            email=None,
            event="refresh_user_mismatch",
            request=request,
            metadata={"expected": user_id, "actual": db_user_id},
        )
        raise HTTPException(status_code=401, detail="refresh_token_invalid")

    user_row = await models.get_user_by_id(user_id)
    email = user_row.get("email") if user_row else None

    claims = await _token_claims(user_id)
    access_token = create_access_token(user_id, claims=claims)
    new_refresh_token, new_jti, new_exp = create_refresh_token(user_id)
    await models.register_refresh_token(
        user_id,
        new_refresh_token,
        new_jti,
        new_exp,
        rotated_from_jti=jti,
    )
    await _record_auth_event(
        user_id=user_id,
        email=email,
        event="refresh_success",
        request=request,
        metadata={"old_jti": jti, "new_jti": new_jti},
    )
    return schemas.Token(access_token=access_token, refresh_token=new_refresh_token)


@router.get("/onboarding/profile-notice")
async def onboarding_profile_notice(current_user: CurrentUser):
    del current_user
    return JSONResponse(
        profile_notice_presentation_service.read_payload(active=badge_projection_service.SURFACE_LIT),
        headers={"Cache-Control": "no-store"},
    )


@router.post("/onboarding/diagnostics", status_code=204)
async def onboarding_diagnostic(
    payload: onboarding_diagnostics.OnboardingDiagnostic,
    current_user: CurrentUser,
):
    if not onboarding_diagnostics.allow(str(current_user["id"])):
        return Response(status_code=429)
    onboarding_diagnostics.record(subject_id=str(current_user["id"]), event=payload)
    return Response(status_code=204)


@router.post("/onboarding/create-profile", response_model=schemas.Profile)
async def create_onboarding_profile(
    payload: schemas.OnboardingCreateProfileRequest,
    current_user: CurrentUser,
):
    user_id = str(current_user["id"])
    auth_subject = await auth_subjects_repo.get_auth_subject(user_id)
    if not auth_subject:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="subject_not_found",
        )
    previous_state = _validated_onboarding_state(auth_subject.get("onboarding_state"))
    if previous_state != "incomplete":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Profilsteget kan bara slutföras från ofullständig onboarding.",
        )

    try:
        saved = await auth_subjects_repo.save_onboarding_profile(
            user_id, display_name=payload.display_name, bio=payload.bio,
            **({"profile_notice_text_version": payload.profile_notice_text_version}
               if payload.profile_notice_text_version is not None else {}),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="profile_not_found") from exc
    if not saved:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Profilsteget kan bara slutföras från ofullständig onboarding.",
        )
    profile = await models.get_profile(user_id)
    if not profile:
        raise HTTPException(status_code=404, detail="profile_not_found")
    return schemas.Profile(**profile)


@router.get(
    "/onboarding/welcome-page",
    response_model=schemas.OnboardingWelcomePageResponse,
)
async def onboarding_welcome_page(
    current_user: CurrentUser,
) -> schemas.OnboardingWelcomePageResponse:
    return await onboarding_welcome_page_projection_service.read_welcome_page_projection(
        current_user=current_user,
    )


@router.post(
    "/onboarding/complete",
    response_model=schemas.OnboardingCompletionResponse,
)
async def complete_onboarding(request: Request, current_user: CurrentUser):
    user_id = str(current_user["id"])
    auth_subject = await auth_subjects_repo.get_auth_subject(user_id)
    if not auth_subject:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="subject_not_found",
        )

    previous_state = _validated_onboarding_state(auth_subject.get("onboarding_state"))
    if previous_state is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="internal_error",
        )
    if previous_state == "incomplete":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Välkomststeget måste bekräftas först.",
        )

    if previous_state == "welcome_pending":
        updated_subject = await _complete_onboarding_at_canonical_route(user_id)
        if not updated_subject:
            latest = await auth_subjects_repo.get_auth_subject(user_id)
            if not latest or latest.get("onboarding_state") != "completed":
                raise HTTPException(status_code=409, detail="internal_error")

    return schemas.OnboardingCompletionResponse(
        status="completed",
        onboarding_state="completed",
        token_refresh_required=True,
    )
