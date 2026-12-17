from fastapi import APIRouter, HTTPException, status

from .. import schemas
from ..auth import CurrentUser
from ..invitation_auth import OptionalInvitationCurrentUser
from ..repositories.invitations import (
    INVITATION_ALREADY_REDEEMED_BY_DIFFERENT_USER,
    INVITATION_ATOMIC_REDEMPTION_FAILED,
    INVITATION_EMAIL_MISMATCH,
    INVITATION_EXPIRED,
    INVITATION_EXISTING_MEMBERSHIP_CONFLICT,
    INVITATION_MEMBERSHIP_REQUIRED,
    INVITATION_NO_ENTITLEMENT,
    INVITATION_NOT_FOUND,
    INVITATION_REVOKED,
    INVITATION_UNDELIVERABLE,
)
from ..schemas.invitations import InvitationEntryResponse
from ..services.invitation_service import InvitationServiceError
from ..services.invitation_activation_service import invitation_activation_service

router = APIRouter(prefix="/invitations", tags=["invitations"])

_ERROR_STATUS = {
    INVITATION_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    INVITATION_EXPIRED: status.HTTP_410_GONE,
    INVITATION_REVOKED: status.HTTP_410_GONE,
    INVITATION_UNDELIVERABLE: status.HTTP_410_GONE,
    INVITATION_EMAIL_MISMATCH: status.HTTP_403_FORBIDDEN,
    INVITATION_ALREADY_REDEEMED_BY_DIFFERENT_USER: status.HTTP_409_CONFLICT,
    INVITATION_NO_ENTITLEMENT: status.HTTP_409_CONFLICT,
    INVITATION_EXISTING_MEMBERSHIP_CONFLICT: status.HTTP_409_CONFLICT,
    INVITATION_MEMBERSHIP_REQUIRED: status.HTTP_409_CONFLICT,
    INVITATION_ATOMIC_REDEMPTION_FAILED: status.HTTP_409_CONFLICT,
}


def _raise_invitation_error(exc: InvitationServiceError) -> None:
    raise HTTPException(
        status_code=_ERROR_STATUS.get(
            exc.code,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        ),
        detail={"code": exc.code},
    )


@router.get("/{token}/entry", response_model=InvitationEntryResponse)
async def invitation_entry(token: str, current_user: OptionalInvitationCurrentUser):
    response = await invitation_activation_service.read_entry(
        token=token, current_user=current_user
    )
    return InvitationEntryResponse(**response)


@router.post("/redeem", response_model=schemas.RedeemResponse)
async def redeem_invitation(
    payload: schemas.RedeemInvitationRequest,
    current_user: CurrentUser,
):
    del payload, current_user
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail={"code": "INVITATION_ACTIVATION_REQUIRED"},
    )
