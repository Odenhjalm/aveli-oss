
from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from .. import schemas
from ..auth import CurrentUser
from ..services import (
    assessment_lighting,
    badge_projection_service,
    credential_service,
    assessment_presentation_service as presentation,
    text_catalog_service,
)

router = APIRouter(prefix="/credentials", tags=["credentials"])

NOT_LIT_DETAIL = "credential_visibility_not_lit"
NOT_FOUND_DETAIL = "credential_not_found"
_NO_STORE = {"Cache-Control": "no-store"}


def _refuse_until_lit() -> None:
    if not badge_projection_service.SURFACE_LIT:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail=NOT_LIT_DETAIL)


@router.post("/visibility")
async def record_visibility(
    payload: schemas.CredentialVisibilityDecision,
    current_user: CurrentUser,
):
    _refuse_until_lit()
    try:
        result = await badge_projection_service.record_visibility_decision(
            user_id=str(current_user["id"]),
            decision=payload.decision,
            consent_text_version=payload.consent_text_version,
        )
    except badge_projection_service.VisibilityDecisionRefusedError as exc:
        if exc.reason == badge_projection_service.REFUSAL_ACCESS_DENIED:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail=exc.reason, headers=_NO_STORE,
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=exc.reason
        ) from exc
    body = text_catalog_service.attach_text_bundles(
        jsonable_encoder(result),
        [text_catalog_service.CREDENTIAL_BUNDLE_ID],
        text_catalog_service.DEFAULT_LOCALE,
    )
    return JSONResponse(body)


@router.get("/verify/{credential_number}")
async def verify_credential(credential_number: str):
    assessment_lighting.refuse_until_lit(surface="verification")
    answer = await credential_service.verify(credential_number=credential_number)
    if answer is None:
        return JSONResponse(
            {
                "detail": {
                    "code": NOT_FOUND_DETAIL,
                    "message": presentation.render_text("credential.verify.not_found"),
                },
                "text_bundles": [presentation.verification_not_found_bundle()],
            },
            status_code=status.HTTP_404_NOT_FOUND,
            headers=_NO_STORE,
        )
    fields = {
        "issued": ("credential.verify.issued", {
            "datum": presentation.format_date(answer["issued_at"]),
            "version": int(answer["assessment_version"]),
        }),
    }
    if answer.get("course_family_name"):
        fields["family"] = ("credential.verify.family", {"familj": answer["course_family_name"]})
    if answer.get("holder_name"):
        fields["holder"] = ("credential.verify.holder", {"namn": answer["holder_name"]})
    answer["presentation"] = presentation.compose_presentation(fields)
    body = text_catalog_service.attach_text_bundles(
        jsonable_encoder(answer),
        [text_catalog_service.CREDENTIAL_VERIFY_BUNDLE_ID],
        text_catalog_service.DEFAULT_LOCALE,
    )
    # The answer may carry a name: it is never cached (ACS01 §4).
    return JSONResponse(body, headers=_NO_STORE)
