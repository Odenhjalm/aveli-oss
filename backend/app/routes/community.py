from pathlib import Path
from fastapi import APIRouter, HTTPException, Query, Response, status
from fastapi.responses import FileResponse

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from .. import models, repositories, schemas
from ..auth import CurrentUser, OptionalCurrentUser
from ..config import settings
from ..services import badge_projection_service, profile_window_service, text_catalog_service
from ..utils.profile_media import profile_media_item_from_row

router = APIRouter(prefix="/community", tags=["community"])

window_router = APIRouter(prefix="/community", tags=["community-window"])

PROFILE_WINDOW_NOT_LIT_DETAIL = "profile_window_not_lit"
PROFILE_WINDOW_NOT_FOUND_DETAIL = "profile_not_found"


def _profile_window_refusal(code: str, *, status_code: int) -> JSONResponse:
    texts = text_catalog_service.get_bundle(
        text_catalog_service.PROFILE_WINDOW_BUNDLE_ID,
        text_catalog_service.DEFAULT_LOCALE,
    )["texts"]
    return JSONResponse(
        {
            "detail": {"code": code, "message": texts["profile_window.unavailable"]},
            "presentation": {
                "body": texts["profile_window.unavailable"],
                "close": texts["profile_window.close"],
            },
        },
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )


@window_router.get("/profiles/{user_id}/window")
async def community_profile_window(user_id: str, current: CurrentUser):
    if not badge_projection_service.SURFACE_LIT:
        return _profile_window_refusal(
            PROFILE_WINDOW_NOT_LIT_DETAIL, status_code=status.HTTP_410_GONE
        )
    window = await profile_window_service.compose_window(
        subject_user_id=user_id, viewer_user_id=str(current["id"])
    )
    if window is None:
        return _profile_window_refusal(
            PROFILE_WINDOW_NOT_FOUND_DETAIL, status_code=status.HTTP_404_NOT_FOUND
        )
    body = text_catalog_service.attach_text_bundles(
        jsonable_encoder(window),
        [text_catalog_service.PROFILE_WINDOW_BUNDLE_ID],
        text_catalog_service.DEFAULT_LOCALE,
    )
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


def _resolve_media_path(subpath: str) -> Path:
    if not subpath:
        raise HTTPException(status_code=400, detail="Path is required")
    base = Path(settings.media_root).resolve()
    target = (base / subpath.lstrip("/")).resolve()
    if not str(target).startswith(str(base)):
        raise HTTPException(status_code=400, detail="Invalid path")
    if not target.exists():
        raise HTTPException(status_code=404, detail="File not found")
    return target


@router.get("/posts", response_model=schemas.CommunityPostListResponse)
async def community_posts(limit: int = Query(default=50, ge=1, le=200)):
    items = await models.list_community_posts(limit)
    return {"items": items}


@router.post(
    "/posts", response_model=schemas.CommunityPost, status_code=status.HTTP_201_CREATED
)
async def community_create_post(
    payload: schemas.CommunityPostCreate,
    current_user: CurrentUser,
):
    content = payload.content.strip()
    if not content:
        raise HTTPException(status_code=422, detail="Inlägget får inte vara tomt")
    row = await models.create_community_post(
        author_id=current_user["id"],
        content=content,
        media_paths=payload.media_paths or [],
    )
    return row


@router.get("/teachers", response_model=schemas.TeacherDirectoryResponse)
async def community_teachers(limit: int = Query(default=100, ge=1, le=200)):
    items = await models.list_teacher_directory(limit)
    return {"items": items}


@router.get("/teachers/{user_id}", response_model=schemas.TeacherDetailResponse)
async def community_teacher_detail(user_id: str, current: OptionalCurrentUser = None):
    teacher = await models.get_teacher_directory_item(user_id)
    meditations = await models.list_teacher_meditations(user_id)

    return {
        "teacher": teacher,
        "services": [],
        "meditations": meditations,
    }


@router.get(
    "/teachers/{user_id}/media",
    response_model=schemas.TeacherProfileMediaPublicResponse,
)
async def community_teacher_profile_media(user_id: str):
    rows = await repositories.list_public_teacher_profile_media(user_id)
    items = [await profile_media_item_from_row(row) for row in rows]
    return schemas.TeacherProfileMediaPublicResponse(
        items=items,
    )


@router.get("/teachers/{user_id}/services")
async def community_teacher_services(user_id: str):
    del user_id
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Sittningar saknar Marketplace Platform-auktoritet i Baseline V2.",
    )


@router.get("/services/{service_id}")
async def community_service_detail(service_id: str):
    del service_id
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Sittningar saknar Marketplace Platform-auktoritet i Baseline V2.",
    )


@router.get(
    "/teachers/{user_id}/meditations",
    response_model=list[schemas.MeditationSummary],
)
async def community_teacher_meditations(user_id: str):
    return await models.list_teacher_meditations(user_id)


@router.get(
    "/profiles/{user_id}",
    response_model=schemas.ProfileDetailResponse,
)
async def community_profile_detail(user_id: str, current: CurrentUser):
    viewer_id = str(current["id"])
    if user_id != viewer_id and str(current.get("role") or "").strip().lower() != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not allowed to access this profile",
        )
    detail = await models.profile_overview(user_id, viewer_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Profile not found")
    return detail


@router.get(
    "/meditations/public",
    response_model=schemas.MeditationListResponse,
)
async def community_public_meditations(
    limit: int = Query(default=100, ge=1, le=500),
):
    items = await models.list_public_meditations(limit)
    return {"items": items}


@router.get("/meditations/audio")
async def community_meditation_audio(path: str = Query(..., min_length=1)):
    file_path = _resolve_media_path(path)
    return FileResponse(file_path)


@router.post(
    "/follows/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def community_follow(user_id: str, current: CurrentUser):
    follower_id = str(current["id"])
    if user_id == follower_id:
        raise HTTPException(status_code=400, detail="Cannot follow yourself")
    await models.follow_user(follower_id, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/follows/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def community_unfollow(user_id: str, current: CurrentUser):
    await models.unfollow_user(str(current["id"]), user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/tarot/requests",
    response_model=schemas.TarotRequestListResponse,
)
async def community_tarot_requests(current: CurrentUser):
    items = await models.list_tarot_requests_for_user(current["id"])
    return {"items": items}


@router.post(
    "/tarot/requests",
    response_model=schemas.TarotRequestRecord,
    status_code=status.HTTP_201_CREATED,
)
async def community_create_tarot_request(
    payload: schemas.TarotRequestCreate,
    current: CurrentUser,
):
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Frågan får inte vara tom")
    row = await models.create_tarot_request(current["id"], question)
    return row


@router.get(
    "/notifications",
    response_model=schemas.NotificationListResponse,
)
async def community_notifications(current: CurrentUser, unread_only: bool = False):
    del current, unread_only
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Notifications have no Baseline V2 authority",
    )


@router.patch(
    "/notifications/{notification_id}",
    response_model=schemas.NotificationRecord,
)
async def community_update_notification(
    notification_id: str,
    payload: schemas.NotificationUpdate,
    current: CurrentUser,
):
    del notification_id, payload, current
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Notifications have no Baseline V2 authority",
    )


@router.get("/services/{service_id}/reviews")
async def service_reviews(service_id: str):
    del service_id
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Omdömen för Sittningar saknar Marketplace Platform-auktoritet i Baseline V2.",
    )


@router.post("/services/{service_id}/reviews", status_code=status.HTTP_410_GONE)
async def service_add_review(
    service_id: str,
    payload: schemas.ReviewCreate,
    current_user: CurrentUser,
):
    del service_id, payload, current_user
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Omdömen för Sittningar saknar Marketplace Platform-auktoritet i Baseline V2.",
    )


@router.get("/messages", response_model=schemas.MessageListResponse)
async def community_messages(
    current: CurrentUser, channel: str = Query(..., min_length=3)
):
    try:
        items = await models.list_channel_messages(channel, str(current["id"]))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    return {"items": items}


@router.post(
    "/messages",
    response_model=schemas.MessageRecord,
    status_code=status.HTTP_201_CREATED,
)
async def community_send_message(
    payload: schemas.MessageCreate,
    current_user: CurrentUser,
):
    content = payload.content.strip()
    if not content:
        raise HTTPException(status_code=422, detail="Meddelandet får inte vara tomt")
    try:
        row = await models.create_channel_message(
            channel=payload.channel,
            sender_id=str(current_user["id"]),
            content=content,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    return row
