from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
from inspect import signature
import uuid
from typing import Annotated, Any
from urllib.parse import urlparse

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import jwt, JWTError

from .config import DEFAULT_SUPABASE_JWKS_URL, DEFAULT_SUPABASE_JWT_ISSUER, settings
from .services import (
    teacher_course_family_operational_index_observability,
    teacher_operations_observability,
)
from .utils.supabase_jwt import SupabaseJwtError, verify_supabase_access_token

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")
oauth2_optional_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)
_CANONICAL_APP_ENTRY_REQUIRED = "canonical_app_entry_required"
_SUPABASE_JWT_AUDIENCE = "authenticated"
_SUPABASE_JWKS_SUFFIX = "/.well-known/jwks.json"


@dataclass(frozen=True, slots=True)
class SupabaseJwtVerificationConfig:
    jwks_url: str
    issuer: str
    audience: str


def _normalize_config_url(value: object) -> str | None:
    if value is None:
        return None
    if hasattr(value, "unicode_string"):
        raw = value.unicode_string()
    else:
        raw = str(value)
    normalized = raw.strip().rstrip("/")
    return normalized or None


def _issuer_from_supabase_url(supabase_url: str) -> str:
    return f"{supabase_url.rstrip('/')}/auth/v1"


def _jwks_url_from_issuer(issuer: str) -> str:
    return f"{issuer.rstrip('/')}{_SUPABASE_JWKS_SUFFIX}"


def _issuer_from_jwks_url(jwks_url: str) -> str | None:
    normalized = jwks_url.rstrip("/")
    if not normalized.endswith(_SUPABASE_JWKS_SUFFIX):
        return None
    return normalized[: -len(_SUPABASE_JWKS_SUFFIX)]


def _validate_supabase_auth_url(*, name: str, value: str, expected_path: str) -> None:
    parsed = urlparse(value)
    if parsed.scheme != "https":
        raise SupabaseJwtError(f"{name} must use https")
    host = (parsed.hostname or "").strip().lower()
    if not host.endswith(".supabase.co"):
        raise SupabaseJwtError(f"{name} must target a Supabase project host")
    if parsed.query or parsed.fragment:
        raise SupabaseJwtError(f"{name} must not include query or fragment")
    if parsed.path.rstrip("/") != expected_path:
        raise SupabaseJwtError(f"{name} must end with {expected_path}")


def supabase_jwt_verification_config() -> SupabaseJwtVerificationConfig:
    supabase_url = _normalize_config_url(settings.supabase_url)
    configured_issuer = _normalize_config_url(settings.supabase_jwt_issuer)
    configured_jwks_url = _normalize_config_url(settings.supabase_jwks_url)

    if configured_issuer:
        issuer = configured_issuer
    elif supabase_url:
        issuer = _issuer_from_supabase_url(supabase_url)
    elif configured_jwks_url:
        inferred_issuer = _issuer_from_jwks_url(configured_jwks_url)
        if inferred_issuer is None:
            raise SupabaseJwtError(
                "SUPABASE_JWKS_URL must end with /.well-known/jwks.json"
            )
        issuer = inferred_issuer
    else:
        raise SupabaseJwtError("Configure a project URL or a dedicated issuer and JWKS URL")

    jwks_url = configured_jwks_url or _jwks_url_from_issuer(issuer)
    expected_jwks_url = _jwks_url_from_issuer(issuer)
    if jwks_url != expected_jwks_url:
        raise SupabaseJwtError("SUPABASE_JWKS_URL must match SUPABASE_JWT_ISSUER")

    if supabase_url:
        expected_issuer = _issuer_from_supabase_url(supabase_url)
        if issuer != expected_issuer:
            raise SupabaseJwtError("SUPABASE_JWT_ISSUER must match SUPABASE_URL")

    _validate_supabase_auth_url(
        name="SUPABASE_JWT_ISSUER",
        value=issuer,
        expected_path="/auth/v1",
    )
    _validate_supabase_auth_url(
        name="SUPABASE_JWKS_URL",
        value=jwks_url,
        expected_path="/auth/v1/.well-known/jwks.json",
    )
    return SupabaseJwtVerificationConfig(
        jwks_url=jwks_url,
        issuer=issuer,
        audience=_SUPABASE_JWT_AUDIENCE,
    )


def decode_jwt(token: str) -> dict[str, Any]:
    """Decode an Aveli-local JWT without triggering python-jose exp verification."""
    return jwt.decode(
        token,
        settings.jwt_secret,
        algorithms=[settings.jwt_algorithm],
        options={"verify_signature": True, "verify_exp": False, "verify_aud": False},
    )


def _decode_access_token(token: str) -> tuple[dict[str, Any], str]:
    try:
        header = jwt.get_unverified_header(token)
    except JWTError as exc:
        raise JWTError("Invalid JWT header") from exc

    alg = str(header.get("alg") or "").strip()
    if alg == settings.jwt_algorithm:
        try:
            payload = decode_jwt(token)
        except JWTError:
            payload = None
        if payload and payload.get("token_type") == "access":
            return payload, "local"

    if alg in {"ES256", "RS256"}:
        try:
            supabase_config = supabase_jwt_verification_config()
            payload = verify_supabase_access_token(
                token,
                jwks_url=supabase_config.jwks_url,
                issuer=supabase_config.issuer,
                audience=supabase_config.audience,
            )
        except SupabaseJwtError as sup_exc:
            raise JWTError("Supabase JWT verification failed") from sup_exc
        return payload, "supabase"

    raise JWTError(f"Unsupported JWT alg: {alg}")


def is_token_expired(payload: dict[str, Any], *, now: datetime | None = None) -> bool:
    exp = payload.get("exp")
    if exp is None:
        return False

    if isinstance(exp, (int, float)):
        exp_dt = datetime.fromtimestamp(exp, tz=timezone.utc)
    elif isinstance(exp, datetime):
        exp_dt = exp if exp.tzinfo else exp.replace(tzinfo=timezone.utc)
    elif isinstance(exp, str):
        try:
            exp_dt = datetime.fromisoformat(exp)
        except ValueError:
            return False
        if exp_dt.tzinfo is None:
            exp_dt = exp_dt.replace(tzinfo=timezone.utc)
    else:
        return False

    now = now or datetime.now(timezone.utc)
    return exp_dt <= now


def create_access_token(
    sub: str,
    expires_minutes: int | None = None,
    *,
    claims: dict[str, Any] | None = None,
) -> str:
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=expires_minutes or settings.jwt_expires_minutes
    )
    to_encode: dict[str, Any] = {"sub": sub, "exp": expire, "token_type": "access"}
    if claims:
        to_encode.update(claims)
    return jwt.encode(to_encode, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_refresh_token(
    sub: str, expires_minutes: int | None = None
) -> tuple[str, str, datetime]:
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=expires_minutes or settings.jwt_refresh_expires_minutes
    )
    jti = str(uuid.uuid4())
    to_encode: dict[str, Any] = {
        "sub": sub,
        "exp": expire,
        "token_type": "refresh",
        "jti": jti,
    }
    token = jwt.encode(to_encode, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return token, jti, expire


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _normalized_subject_role(role: object) -> str | None:
    normalized = str(role or "").strip().lower()
    if normalized in {"learner", "teacher", "admin"}:
        return normalized
    return None


def _validated_onboarding_state(value: object) -> str | None:
    normalized = str(value or "").strip().lower()
    if normalized in {"incomplete", "welcome_pending", "completed"}:
        return normalized
    return None


def _validated_active_deletion_state(value: object) -> str | None:
    normalized = str(value or "active").strip().lower()
    if normalized == "active":
        return normalized
    return None


async def _build_current_user(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    from .repositories.auth import get_user_by_id
    from .repositories.auth_subjects import ensure_authenticated_auth_subject
    from .repositories.profiles import get_profile

    user = await get_user_by_id(user_id)
    if user is None:
        raise ValueError("Canonical auth user missing")

    auth_subject = await ensure_authenticated_auth_subject(
        user_id,
        email=user.get("email") or payload.get("email"),
    )
    if auth_subject is None:
        raise ValueError("Canonical auth subject missing")

    deletion_state = _validated_active_deletion_state(
        auth_subject.get("deletion_state")
    )
    normalized_role = _normalized_subject_role(auth_subject.get("role"))
    onboarding_state = _validated_onboarding_state(auth_subject.get("onboarding_state"))
    if deletion_state is None:
        raise ValueError("Canonical auth subject is not active")
    if normalized_role is None:
        raise ValueError("Canonical role authority missing")
    if onboarding_state is None:
        raise ValueError("Canonical onboarding_state invalid")

    profile = await get_profile(user_id)

    return {
        "id": user_id,
        "email": user.get("email") or payload.get("email"),
        "onboarding_state": onboarding_state,
        "role": normalized_role,
        "display_name": profile.get("display_name") if profile else None,
        "bio": profile.get("bio") if profile else None,
        "photo_url": profile.get("photo_url") if profile else None,
    }


async def get_current_user(
    request: Request,
    token: Annotated[str, Depends(oauth2_scheme)],
):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="unauthenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )
    observe_teacher_operations = (
        teacher_operations_observability.is_teacher_operations_request(request)
    )
    observe_operational_index = (
        teacher_course_family_operational_index_observability
        .is_operational_index_request(request)
    )
    started_at = None
    operational_index_started_at = None
    if observe_teacher_operations:
        started_at = teacher_operations_observability.start_boundary(
            "identity_resolution_started",
            "identity_resolution",
            request=request,
        )
    if observe_operational_index:
        operational_index_started_at = (
            teacher_course_family_operational_index_observability.start_boundary(
                "identity_resolution_started",
                "identity_resolution",
                request=request,
            )
        )
    try:
        try:
            payload, source = _decode_access_token(token)
            if is_token_expired(payload):
                raise credentials_exception
            user_id: str | None = payload.get("sub")
            token_type = payload.get("token_type", "access")
            if user_id is None:
                raise credentials_exception
            if source == "local" and token_type != "access":
                raise credentials_exception
        except JWTError as exc:
            raise credentials_exception from exc
        except HTTPException:
            raise
        except Exception as exc:  # pragma: no cover
            raise credentials_exception from exc

        try:
            current_user = await _build_current_user(user_id, payload)
        except ValueError as exc:
            raise credentials_exception from exc
    except Exception as exc:
        if observe_teacher_operations:
            teacher_operations_observability.complete_boundary(
                "identity_resolution_completed",
                "identity_resolution",
                "failed",
                started_at=started_at,
                failure_class=teacher_operations_observability.failure_class(exc),
                request=request,
            )
        if observe_operational_index:
            teacher_course_family_operational_index_observability.complete_boundary(
                "identity_resolution_completed",
                "identity_resolution",
                "failed",
                started_at=operational_index_started_at,
                failure_class=(
                    teacher_course_family_operational_index_observability
                    .safe_exception_class(exc)
                ),
                request=request,
            )
        raise
    if observe_teacher_operations:
        teacher_operations_observability.complete_boundary(
            "identity_resolution_completed",
            "identity_resolution",
            "completed",
            started_at=started_at,
            request=request,
        )
    if observe_operational_index:
        teacher_course_family_operational_index_observability.complete_boundary(
            "identity_resolution_completed",
            "identity_resolution",
            "completed",
            started_at=operational_index_started_at,
            request=request,
        )
    from .services import connect_activity_source

    connect_activity_source.note_visit(current_user["id"])
    return current_user


async def get_optional_user(
    token: Annotated[str | None, Depends(oauth2_optional_scheme)],
):
    if not token:
        return None
    try:
        payload, source = _decode_access_token(token)
        if is_token_expired(payload):
            return None
        user_id: str | None = payload.get("sub")
        token_type = payload.get("token_type", "access")
        if user_id is None:
            return None
        if source == "local" and token_type != "access":
            return None
    except JWTError:
        return None
    except Exception:  # pragma: no cover
        return None

    try:
        current_user = await _build_current_user(user_id, payload)
    except ValueError:
        return None
    from .services import connect_activity_source

    connect_activity_source.note_visit(current_user["id"])
    return current_user


CurrentUser = Annotated[dict, Depends(get_current_user)]
OptionalCurrentUser = Annotated[dict | None, Depends(get_optional_user)]


async def require_app_entry(
    current: CurrentUser,
    request: Request | None = None,
) -> dict[str, Any]:
    from .routes.entry_state import build_entry_state

    observe_operational_index = (
        teacher_course_family_operational_index_observability
        .is_operational_index_request(request)
    )
    started_at = None
    if observe_operational_index:
        started_at = (
            teacher_course_family_operational_index_observability.start_boundary(
                "app_entry_resolution_started",
                "app_entry_resolution",
                request=request,
            )
        )
    try:
        entry_state = await build_entry_state(current)
        if not entry_state.can_enter_app:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=_CANONICAL_APP_ENTRY_REQUIRED,
            )
    except Exception as exc:
        if observe_operational_index:
            failure_class = (
                "app_entry_denied"
                if isinstance(exc, HTTPException) and exc.status_code == 403
                else teacher_course_family_operational_index_observability.safe_exception_class(
                    exc
                )
            )
            teacher_course_family_operational_index_observability.complete_boundary(
                "app_entry_resolution_completed",
                "app_entry_resolution",
                "failed",
                started_at=started_at,
                failure_class=failure_class,
                request=request,
            )
        raise
    if observe_operational_index:
        teacher_course_family_operational_index_observability.complete_boundary(
            "app_entry_resolution_completed",
            "app_entry_resolution",
            "completed",
            started_at=started_at,
            request=request,
        )
    return current


# Direct callers may omit Request. Keep the concrete type for FastAPI injection and preserve dependency overrides.
_app_entry_signature = signature(require_app_entry)
setattr(
    require_app_entry,
    "__signature__",
    _app_entry_signature.replace(
        parameters=[
            parameter.replace(annotation=Request)
            if parameter.name == "request"
            else parameter
            for parameter in _app_entry_signature.parameters.values()
        ],
    ),
)
AppEntryUser = Annotated[dict, Depends(require_app_entry)]
