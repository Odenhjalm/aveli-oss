from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from ..config import settings
from ..repositories import apple_app_store_notifications
from ..services.app_store_server_notifications import (
    AppStoreServerNotificationVerificationError,
    AppStoreServerNotificationVerifier,
)
from ..services.apple_app_store_notification_settlement import (
    AppleAppStoreNotificationSettlementError,
    process_app_store_server_notification,
)
from ..services.apple_jws_verifier import AppleJWSVerificationError


router = APIRouter(
    prefix="/api/app-store-server",
    tags=["app-store-server-notifications"],
)


class AppStoreServerNotificationPayload(BaseModel):
    signed_payload: str = Field(alias="signedPayload", min_length=1)


class AppStoreServerNotificationAck(BaseModel):
    status: str
    notification_uuid: str
    replayed: bool = False


def _required_bundle_id() -> str:
    bundle_id = str(settings.apple_iap_bundle_id or "").strip()
    if not bundle_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="apple_bundle_id_required",
        )
    return bundle_id


def _required_environment() -> str:
    environment = str(
        settings.apple_app_store_server_environment
        or settings.apple_iap_environment
        or ""
    ).strip()
    if not environment:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="apple_environment_required",
        )
    return environment


@router.post(
    "/notifications/v2",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AppStoreServerNotificationAck,
)
async def receive_app_store_server_notification_v2(
    payload: AppStoreServerNotificationPayload,
) -> AppStoreServerNotificationAck:
    if not settings.apple_app_store_notifications_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="app_store_notifications_disabled",
        )

    try:
        notification = AppStoreServerNotificationVerifier().verify_notification(
            payload.signed_payload,
            expected_bundle_id=_required_bundle_id(),
            expected_environment=_required_environment(),
        )
        stored = await apple_app_store_notifications.store_notification(notification)
        if settings.apple_app_store_notification_settlement_enabled:
            await process_app_store_server_notification(
                notification,
                stored=stored,
            )
    except (
        AppleJWSVerificationError,
        AppStoreServerNotificationVerificationError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except apple_app_store_notifications.AppleAppStoreNotificationCollisionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except AppleAppStoreNotificationSettlementError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return AppStoreServerNotificationAck(
        status="replayed" if stored.replayed else "stored",
        notification_uuid=stored.record.notification_uuid,
        replayed=stored.replayed,
    )


__all__ = ["router"]
