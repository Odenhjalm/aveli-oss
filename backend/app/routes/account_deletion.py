from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..auth import CurrentUser, oauth2_scheme
from ..schemas.account_deletion import (
    AccountDeletionSelfServiceExecuteRequest,
    AccountDeletionSelfServiceExecuteResponse,
    AccountDeletionSelfServicePreflightResponse,
)
from ..services import account_deletion_service
from .auth import _enforce_login_rate_limit

router = APIRouter(prefix="/account/deletion", tags=["account-deletion"])


@router.post(
    "/preflight",
    response_model=AccountDeletionSelfServicePreflightResponse,
)
async def self_service_account_deletion_preflight(current: CurrentUser):
    result = await account_deletion_service.build_self_service_deletion_preflight(
        current
    )
    return AccountDeletionSelfServicePreflightResponse.model_validate(result)


@router.post(
    "/execute",
    response_model=AccountDeletionSelfServiceExecuteResponse,
)
async def self_service_account_deletion_execute(
    body: AccountDeletionSelfServiceExecuteRequest,
    request: Request,
    token: Annotated[str, Depends(oauth2_scheme)],
):
    try:
        current = await account_deletion_service.resolve_self_service_deletion_actor_for_replay(
            token
        )
        if (
            body.password is not None
            and current.get("deletion_state", "active") == "active"
            and not _enforce_login_rate_limit(request, current.get("email"))
        ):
            raise HTTPException(status_code=429, detail={"code": "rate_limited"})
        result = (
            await account_deletion_service.execute_or_replay_self_service_deletion_saga(
                current,
                preflight_digest=body.preflight_digest,
                premium_access_relinquish_acknowledged=(
                    body.premium_access_relinquish_acknowledged
                ),
                **(
                    {"password": body.password.get_secret_value()}
                    if body.password is not None
                    else {}
                ),
            )
        )
    except account_deletion_service.AccountDeletionReplayAuthenticationFailed as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=exc.code,
        ) from exc
    except account_deletion_service.AccountDeletionExecutionDisabled as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=exc.code,
        ) from exc
    except account_deletion_service.AccountDeletionExecutionVerificationFailed as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, **exc.details},
        ) from exc
    except account_deletion_service.AccountDeletionExecutionBlocked as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, **exc.details},
        ) from exc

    return AccountDeletionSelfServiceExecuteResponse.model_validate(result)
