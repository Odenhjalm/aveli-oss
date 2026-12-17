from fastapi import APIRouter, HTTPException, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from ..auth import CurrentUser
from ..beta_route_dependencies import BetaCurrentUserRoute
from .. import models, schemas
from ..services import badge_projection_service, text_catalog_service
from ..utils.profile_media import profile_projection_with_avatar

router = APIRouter(prefix="/profiles", tags=["profiles"])


@router.get("/me", response_model=schemas.Profile)
async def get_me(current_user: CurrentUser):
    profile = await models.get_profile(current_user["id"])
    if not profile:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="profile_not_found",
        )
    profile = await profile_projection_with_avatar(profile)
    if not badge_projection_service.SURFACE_LIT:
        return schemas.Profile(**profile)
    composed = await badge_projection_service.project_badges(user_id=str(current_user["id"]))
    payload = schemas.Profile(**profile).model_dump(mode="json")
    payload["badges"] = jsonable_encoder(composed["badges"])
    payload["badges_visible"] = composed["badges_visible"]
    # The version of `credential.badges.optin.body` the surface shows; the choice is
    # recorded with it (CRED01 Law 9, Law 16), so the client sends what it was given.
    payload["badges_consent_text_version"] = text_catalog_service.CREDENTIAL_CONSENT_TEXT_VERSION
    payload = text_catalog_service.attach_text_bundles(
        payload,
        [text_catalog_service.CREDENTIAL_BUNDLE_ID],
        text_catalog_service.DEFAULT_LOCALE,
    )
    return JSONResponse(payload)


@router.patch("/me", response_model=schemas.Profile)
async def patch_me(
    payload: schemas.ProfileUpdate,
    current_user: CurrentUser,
    _beta_policy: BetaCurrentUserRoute,
):
    del _beta_policy
    if not any(
        [
            payload.display_name is not None,
            payload.bio is not None,
        ]
    ):
        profile = await models.get_profile(current_user["id"])
        if not profile:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="profile_not_found",
            )
        profile = await profile_projection_with_avatar(profile)
        return schemas.Profile(**profile)

    existing = await models.get_profile(current_user["id"])
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="profile_not_found",
        )

    updated = await models.update_profile(
        current_user["id"],
        display_name=payload.display_name,
        bio=payload.bio,
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="profile_not_found",
        )
    updated = await profile_projection_with_avatar(updated)
    return schemas.Profile(**updated)
