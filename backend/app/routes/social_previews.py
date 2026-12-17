from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse

from ..db import pool
from ..services import special_offer_social_preview_service


router = APIRouter(prefix="/api/social-previews", tags=["social-previews"])


@router.get("/offers/{special_offer_id}", response_class=HTMLResponse)
async def special_offer_social_preview(special_offer_id: UUID) -> HTMLResponse:
    try:
        html = (
            await special_offer_social_preview_service.build_special_offer_social_preview_html(
                pool,
                special_offer_id=special_offer_id,
            )
        )
    except special_offer_social_preview_service.SpecialOfferSocialPreviewError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error_code": exc.error_code},
        ) from exc
    return HTMLResponse(
        content=html,
        headers=special_offer_social_preview_service.social_preview_response_headers(),
    )


__all__ = ["router"]
