from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, HTTPException, Query

from .. import schemas
from ..auth import OptionalCurrentUser
from ..services import discovery_projection_service

router = APIRouter(prefix="/api", tags=["discovery"])


@router.get(
    "/discovery/feed",
    response_model=schemas.DiscoveryFeedResponse,
)
async def typed_discovery_feed(
    surface: schemas.DiscoveryFeedSurface = Query(default="course_catalog"),
    limit: int | None = Query(default=None, ge=1, le=100),
) -> schemas.DiscoveryFeedResponse:
    try:
        return await discovery_projection_service.read_typed_discovery_feed(
            surface=surface,
            limit=limit,
        )
    except discovery_projection_service.DiscoveryProjectionError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error_code": exc.error_code},
        ) from exc


@router.get(
    "/discovery/course-catalog/featured-packages",
    response_model=schemas.DiscoveryFeedResponse,
)
async def course_catalog_featured_packages(
    limit: int | None = Query(default=None, ge=1, le=10),
) -> schemas.DiscoveryFeedResponse:
    try:
        return await discovery_projection_service.read_course_catalog_featured_packages(
            limit=limit,
        )
    except discovery_projection_service.DiscoveryProjectionError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error_code": exc.error_code},
        ) from exc


@router.get(
    "/special-offers/{special_offer_id}/package-preview",
    response_model=schemas.SpecialOfferPackagePreviewResponse,
)
async def special_offer_package_preview(
    special_offer_id: UUID,
) -> schemas.SpecialOfferPackagePreviewResponse:
    try:
        return await discovery_projection_service.read_special_offer_package_preview(
            special_offer_id,
        )
    except discovery_projection_service.DiscoveryProjectionError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error_code": exc.error_code},
        ) from exc


@router.get(
    "/special-offers/{special_offer_id}/package-view",
    response_model=schemas.SpecialOfferPackageViewResponse,
)
async def special_offer_package_view(
    special_offer_id: UUID,
    current: OptionalCurrentUser,
) -> schemas.SpecialOfferPackageViewResponse:
    try:
        # Render a closed view for ended offers using the same projection as the internal checks.
        return await discovery_projection_service.read_special_offer_package_view(
            special_offer_id,
            current_user=current,
            closed_view=True,
        )
    except discovery_projection_service.DiscoveryProjectionError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error_code": exc.error_code},
        ) from exc
