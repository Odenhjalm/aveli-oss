from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
from typing import Literal

from jose import JWTError

from ..auth import decode_jwt, is_token_expired
from ..repositories import auth as auth_repo
from ..repositories import auth_subjects as auth_subjects_repo


RecoveryOutcome = Literal[
    "session_valid",
    "session_refreshed",
    "reauthentication_required",
    "session_revoked",
    "session_expired_unrecoverable",
    "invalid_recovery_request",
]


@dataclass(frozen=True, slots=True)
class SessionRecoveryClassification:
    outcome: RecoveryOutcome
    user_id: str | None = None
    refresh_token: str | None = None
    refresh_jti: str | None = None


@dataclass(frozen=True, slots=True)
class _TokenEvidence:
    state: Literal["absent", "invalid", "valid", "expired"]
    subject: str | None = None
    jti: str | None = None


def bearer_access_token(authorization: str | None) -> tuple[str | None, bool]:
    """Return optional Aveli bearer material and whether its transport is malformed."""
    if authorization is None:
        return None, False
    scheme, separator, token = authorization.partition(" ")
    if separator != " " or scheme.lower() != "bearer" or not token.strip():
        return None, True
    if token != token.strip() or " " in token:
        return None, True
    return token, False


def _decode_local_token(token: str | None, *, token_type: str) -> _TokenEvidence:
    if token is None:
        return _TokenEvidence("absent")
    if not token:
        return _TokenEvidence("invalid")
    try:
        payload = decode_jwt(token)
    except JWTError:
        return _TokenEvidence("invalid")
    subject = payload.get("sub")
    if payload.get("token_type") != token_type or not isinstance(subject, str):
        return _TokenEvidence("invalid")
    normalized_subject = subject.strip()
    if not normalized_subject:
        return _TokenEvidence("invalid")
    jti = payload.get("jti")
    if token_type == "refresh" and (not isinstance(jti, str) or not jti.strip()):
        return _TokenEvidence("invalid")
    state: Literal["valid", "expired"] = (
        "expired" if is_token_expired(payload) else "valid"
    )
    return _TokenEvidence(
        state,
        subject=normalized_subject,
        jti=jti.strip() if isinstance(jti, str) else None,
    )


async def _subject_is_active(user_id: str) -> bool:
    subject = await auth_subjects_repo.get_auth_subject(user_id)
    return bool(
        subject
        and str(subject.get("deletion_state") or "active").strip().lower()
        == "active"
    )


def _row_is_expired(row: dict[str, object]) -> bool:
    expires_at = row.get("expires_at")
    if not isinstance(expires_at, datetime):
        return False
    normalized = (
        expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=timezone.utc)
    )
    return normalized <= datetime.now(timezone.utc)


async def classify_session_recovery(
    *,
    access_token: str | None,
    malformed_access_transport: bool,
    refresh_token: str | None,
) -> SessionRecoveryClassification:
    if malformed_access_transport:
        return SessionRecoveryClassification("invalid_recovery_request")

    access = _decode_local_token(access_token, token_type="access")
    refresh = _decode_local_token(refresh_token, token_type="refresh")
    if access.state == "invalid" or refresh.state == "invalid":
        return SessionRecoveryClassification("invalid_recovery_request")

    evidence_subjects = {
        evidence.subject
        for evidence in (access, refresh)
        if evidence.subject is not None
    }
    if len(evidence_subjects) > 1:
        return SessionRecoveryClassification("invalid_recovery_request")

    refresh_row: dict[str, object] | None = None
    if refresh.state != "absent":
        assert refresh.jti is not None
        raw_row = await auth_repo.get_refresh_token(refresh.jti)
        if raw_row is None:
            return SessionRecoveryClassification("invalid_recovery_request")
        refresh_row = dict(raw_row)
        if str(refresh_row.get("user_id") or "") != refresh.subject:
            return SessionRecoveryClassification("invalid_recovery_request")
        expected_hash = hashlib.sha256((refresh_token or "").encode("utf-8")).hexdigest()
        if not hmac.compare_digest(
            str(refresh_row.get("token_hash") or ""), expected_hash
        ):
            return SessionRecoveryClassification("invalid_recovery_request")

    user_id = next(iter(evidence_subjects), None)
    if user_id is not None and not await _subject_is_active(user_id):
        return SessionRecoveryClassification("session_revoked")
    if refresh_row is not None and (
        refresh_row.get("revoked_at") is not None
        or refresh_row.get("rotated_at") is not None
    ):
        return SessionRecoveryClassification("session_revoked")

    if access.state == "valid":
        return SessionRecoveryClassification("session_valid", user_id=user_id)

    refresh_expired = (
        refresh.state == "expired"
        or (refresh_row is not None and _row_is_expired(refresh_row))
    )
    if refresh.state == "valid" and not refresh_expired:
        return SessionRecoveryClassification(
            "session_refreshed",
            user_id=refresh.subject,
            refresh_token=refresh_token,
            refresh_jti=refresh.jti,
        )

    if access.state == "expired" or refresh_expired:
        return SessionRecoveryClassification("session_expired_unrecoverable")
    return SessionRecoveryClassification("reauthentication_required")
