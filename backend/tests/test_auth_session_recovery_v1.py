from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib

import pytest
from pydantic import ValidationError

from app import schemas
from app.auth import create_access_token, create_refresh_token
from app.routes import auth as auth_routes
from app.services import auth_session_recovery


USER_ID = "11111111-1111-1111-1111-111111111111"
OTHER_USER_ID = "22222222-2222-2222-2222-222222222222"


def _refresh_row(
    token: str,
    *,
    user_id: str = USER_ID,
    expires_at: datetime | None = None,
    revoked: bool = False,
    rotated: bool = False,
) -> dict[str, object]:
    return {
        "user_id": user_id,
        "token_hash": hashlib.sha256(token.encode("utf-8")).hexdigest(),
        "expires_at": expires_at
        or datetime.now(timezone.utc) + timedelta(hours=1),
        "revoked_at": datetime.now(timezone.utc) if revoked else None,
        "rotated_at": datetime.now(timezone.utc) if rotated else None,
    }


def _install_active_subject(monkeypatch: pytest.MonkeyPatch) -> None:
    async def get_auth_subject(user_id: str) -> dict[str, object]:
        return {"user_id": user_id, "deletion_state": "active"}

    monkeypatch.setattr(
        auth_session_recovery.auth_subjects_repo,
        "get_auth_subject",
        get_auth_subject,
    )


def _install_refresh_row(
    monkeypatch: pytest.MonkeyPatch,
    row: dict[str, object] | None,
) -> None:
    async def get_refresh_token(jti: str) -> dict[str, object] | None:
        del jti
        return row

    monkeypatch.setattr(
        auth_session_recovery.auth_repo,
        "get_refresh_token",
        get_refresh_token,
    )


@pytest.mark.anyio("asyncio")
async def test_v1_classifies_valid_access_without_rotating_refresh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_active_subject(monkeypatch)
    result = await auth_session_recovery.classify_session_recovery(
        access_token=create_access_token(USER_ID),
        malformed_access_transport=False,
        refresh_token=None,
    )
    assert result.outcome == "session_valid"
    assert result.user_id == USER_ID
    assert result.refresh_jti is None


@pytest.mark.anyio("asyncio")
async def test_v1_classifies_refreshable_lost_access_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_active_subject(monkeypatch)
    refresh_token, refresh_jti, refresh_exp = create_refresh_token(USER_ID)
    _install_refresh_row(
        monkeypatch,
        _refresh_row(refresh_token, expires_at=refresh_exp),
    )

    result = await auth_session_recovery.classify_session_recovery(
        access_token=None,
        malformed_access_transport=False,
        refresh_token=refresh_token,
    )

    assert result.outcome == "session_refreshed"
    assert result.user_id == USER_ID
    assert result.refresh_jti == refresh_jti
    assert result.refresh_token == refresh_token


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("row_state", ["revoked", "rotated"])
async def test_v1_classifies_authoritatively_inactive_refresh_as_revoked(
    monkeypatch: pytest.MonkeyPatch,
    row_state: str,
) -> None:
    _install_active_subject(monkeypatch)
    refresh_token, _, refresh_exp = create_refresh_token(USER_ID)
    _install_refresh_row(
        monkeypatch,
        _refresh_row(
            refresh_token,
            expires_at=refresh_exp,
            revoked=row_state == "revoked",
            rotated=row_state == "rotated",
        ),
    )
    result = await auth_session_recovery.classify_session_recovery(
        access_token=None,
        malformed_access_transport=False,
        refresh_token=refresh_token,
    )
    assert result.outcome == "session_revoked"


@pytest.mark.anyio("asyncio")
async def test_v1_classifies_expired_session_without_refresh_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_active_subject(monkeypatch)
    result = await auth_session_recovery.classify_session_recovery(
        access_token=create_access_token(USER_ID, expires_minutes=-1),
        malformed_access_transport=False,
        refresh_token=None,
    )
    assert result.outcome == "session_expired_unrecoverable"


@pytest.mark.anyio("asyncio")
async def test_v1_fails_closed_for_subject_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    refresh_token, _, refresh_exp = create_refresh_token(OTHER_USER_ID)
    _install_refresh_row(
        monkeypatch,
        _refresh_row(
            refresh_token,
            user_id=OTHER_USER_ID,
            expires_at=refresh_exp,
        ),
    )
    result = await auth_session_recovery.classify_session_recovery(
        access_token=create_access_token(USER_ID),
        malformed_access_transport=False,
        refresh_token=refresh_token,
    )
    assert result.outcome == "invalid_recovery_request"


@pytest.mark.anyio("asyncio")
async def test_v1_classifies_absent_local_material_as_reauthentication_required() -> None:
    result = await auth_session_recovery.classify_session_recovery(
        access_token=None,
        malformed_access_transport=False,
        refresh_token=None,
    )
    assert result.outcome == "reauthentication_required"


def test_v1_request_admission_preserves_bounded_legacy_protocol() -> None:
    legacy = schemas.TokenRefreshRequest(refresh_token="legacy-refresh")
    assert legacy.recovery_version is None
    assert legacy.refresh_token == "legacy-refresh"

    recovery = schemas.TokenRefreshRequest(
        recovery_version="auth_session_recovery.v1",
        refresh_token=None,
    )
    assert recovery.refresh_token is None

    with pytest.raises(ValidationError):
        schemas.TokenRefreshRequest(
            recovery_version="auth_session_recovery.v2",
            refresh_token=None,
        )
    with pytest.raises(ValidationError):
        schemas.TokenRefreshRequest(recovery_version="auth_session_recovery.v1")


@pytest.mark.parametrize(
    "outcome",
    [
        "session_valid",
        "session_refreshed",
        "reauthentication_required",
        "session_revoked",
        "session_expired_unrecoverable",
        "invalid_recovery_request",
        "provider_temporarily_unavailable",
    ],
)
def test_v1_response_factory_enforces_exact_matrix_and_token_boundary(
    outcome: schemas.AuthSessionRecoveryOutcome,
) -> None:
    response = auth_routes._recovery_response(
        outcome,
        access_token="access" if outcome == "session_refreshed" else None,
        refresh_token="refresh" if outcome == "session_refreshed" else None,
    )
    payload = response.model_dump()
    assert payload["recovery_version"] == "auth_session_recovery.v1"
    assert payload["outcome"] == outcome
    if outcome == "session_refreshed":
        assert payload["access_token"] == "access"
        assert payload["token_type"] == "bearer"
        assert payload["refresh_token"] == "refresh"
    else:
        assert "access_token" not in payload
        assert "token_type" not in payload
        assert "refresh_token" not in payload
