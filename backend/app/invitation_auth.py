"""Invitation continuity permits anonymity only when no session is presented."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security.utils import get_authorization_scheme_param

from .auth import get_current_user


async def get_optional_invitation_user(request: Request) -> dict | None:
    authorization = request.headers.get("authorization")
    if authorization is None:
        return None
    scheme, token = get_authorization_scheme_param(authorization)
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="unauthenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    # Preserve canonical 401 responses, including expiry, so the client can
    # refresh and revalidate the same identity. Never downgrade a bad bearer
    # to an anonymous signup or password-required branch.
    return await get_current_user(request=request, token=token)


OptionalInvitationCurrentUser = Annotated[dict | None, Depends(get_optional_invitation_user)]
