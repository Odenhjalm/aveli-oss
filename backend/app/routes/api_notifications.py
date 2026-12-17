from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, Response, status

from ..auth import AppEntryUser
from ..schemas import notifications as notification_schemas
from ..services import notification_service, text_catalog_service


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.post(
    "/devices",
    response_model=notification_schemas.DeviceRecord,
    status_code=status.HTTP_201_CREATED,
)
async def register_device(
    payload: notification_schemas.DeviceRegisterRequest,
    current: AppEntryUser,
):
    result = await notification_service.register_device(
        user_id=str(current["id"]),
        push_token=payload.push_token,
        platform=payload.platform,
    )
    return result.device


@router.delete(
    "/devices/{device_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_device(device_id: str, current: AppEntryUser):
    deactivated = await notification_service.deactivate_device(
        user_id=str(current["id"]),
        device_id=device_id,
    )
    if not deactivated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="device_not_found",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/preferences",
    response_model=notification_schemas.NotificationPreferenceListResponse,
)
async def list_preferences(current: AppEntryUser):
    items = await notification_service.list_notification_preferences(
        user_id=str(current["id"]),
    )
    # The profile surface's contract_text rides with the data. While the
    # bundle's wording is unregistered the catalog fails closed and the list
    # ships without texts — the frontend then renders no settings section and
    # invents nothing. Loud, not silent: the missing wording is logged so the
    # absence is an observable state, never a mystery.
    try:
        text_bundles = [
            text_catalog_service.get_bundle(
                text_catalog_service.PROFILE_NOTIFICATION_PREFERENCES_BUNDLE_ID,
                text_catalog_service.DEFAULT_LOCALE,
            )
        ]
    except text_catalog_service.TextCatalogError:
        logger.warning(
            "profile_notification_preferences_texts_missing",
            extra={
                "profile_notification_preferences": {
                    "event_type": "text_bundle_unavailable",
                    "result": "section_not_rendered",
                }
            },
        )
        text_bundles = []
    return {"items": items, "text_bundles": text_bundles}


@router.patch(
    "/preferences/{notification_type}",
    response_model=notification_schemas.NotificationPreferenceRecord,
)
async def update_preference(
    notification_type: str,
    payload: notification_schemas.NotificationPreferenceUpdateRequest,
    current: AppEntryUser,
):
    try:
        result = await notification_service.set_notification_preference(
            user_id=str(current["id"]),
            type=notification_type,
            push_enabled=payload.push_enabled,
            in_app_enabled=payload.in_app_enabled,
            email_enabled=payload.email_enabled,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return result.preference


@router.patch(
    "/{notification_id}/read",
    response_model=notification_schemas.NotificationHeaderItem,
)
async def mark_read(notification_id: str, current: AppEntryUser):
    notification = await notification_service.mark_notification_read_for_header(
        user_id=str(current["id"]),
        notification_id=notification_id,
    )
    if notification is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="notification_not_found",
        )
    return notification


@router.get("/pro-decisions")
async def list_pro_decisions(current: AppEntryUser):
    return {"decisions": await notification_service.list_unread_pro_decisions(user_id=str(current["id"]))}


@router.get("", response_model=notification_schemas.NotificationListResponse)
async def list_notifications(
    current: AppEntryUser,
    limit: int = Query(default=50, ge=1, le=100),
):
    read_model = await notification_service.list_notification_header_read_model(
        user_id=str(current["id"]),
        limit=limit,
    )
    return {
        "show_notifications_bar": read_model.show_notifications_bar,
        "notifications": read_model.notifications,
    }
