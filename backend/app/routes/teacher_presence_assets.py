from __future__ import annotations

from pathlib import Path
from uuid import UUID

import httpx
from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from .. import schemas
from ..permissions import TeacherEntryUser
from ..services import (
    live_background_runtime_service,
    storage_service,
    teacher_presence_assets_service,
)
from ..utils.http_headers import build_content_disposition

router = APIRouter(prefix="/api/teacher-presence/assets", tags=["teacher-presence"])


def _teacher_id(current: TeacherEntryUser) -> str:
    return str(current["id"])


def _raise_presence_error(
    exc: teacher_presence_assets_service.TeacherPresenceAssetError,
) -> None:
    raise teacher_presence_assets_service.http_error(exc) from exc


@router.get(
    "/effects/surface",
    response_model=live_background_runtime_service.LiveBackgroundSurface,
)
async def read_live_background_surface(current: TeacherEntryUser, response: Response):
    del current
    response.headers["Cache-Control"] = "no-store"
    return live_background_runtime_service.read_surface()


@router.get(
    "/effects/preflight/surface",
    response_model=live_background_runtime_service.LiveBackgroundPreflightSurface,
)
async def read_live_background_preflight_surface(current: TeacherEntryUser, response: Response):
    del current
    response.headers["Cache-Control"] = "no-store"
    return live_background_runtime_service.read_preflight_surface()


@router.get(
    "/effects/fallback-warning/surface",
    response_model=live_background_runtime_service.LiveBackgroundFallbackWarningSurface,
)
async def read_live_background_fallback_warning_surface(
    current: TeacherEntryUser, response: Response
):
    del current
    response.headers["Cache-Control"] = "no-store"
    return live_background_runtime_service.read_fallback_warning_surface()


@router.post("/effects/diagnostics", status_code=204)
async def record_live_background_diagnostic(
    payload: live_background_runtime_service.LiveBackgroundDiagnostic,
    current: TeacherEntryUser,
):
    if not live_background_runtime_service.allow(_teacher_id(current)):
        return Response(status_code=429, headers={"Cache-Control": "no-store"})
    live_background_runtime_service.record(payload)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post("/effects/diagnostics/v2", status_code=204)
async def record_live_background_diagnostic_v2(
    payload: live_background_runtime_service.LiveBackgroundDiagnosticV2,
    current: TeacherEntryUser,
):
    if not live_background_runtime_service.allow(_teacher_id(current)):
        return Response(status_code=429, headers={"Cache-Control": "no-store"})
    live_background_runtime_service.record_v2(payload)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post(
    "/upload-intent",
    response_model=schemas.TeacherPresenceAssetUploadIntentResponse,
)
async def create_teacher_presence_asset_upload_intent(
    payload: schemas.TeacherPresenceAssetUploadIntentRequest,
    current: TeacherEntryUser,
):
    try:
        return await teacher_presence_assets_service.create_upload_intent(
            teacher_id=_teacher_id(current),
            filename=payload.filename,
            mime_type=payload.mime_type,
            size_bytes=payload.size_bytes,
            display_name=payload.display_name,
        )
    except teacher_presence_assets_service.TeacherPresenceAssetError as exc:
        _raise_presence_error(exc)


@router.get(
    "/library",
    response_model=schemas.TeacherPresenceAssetLibraryProjection,
)
async def read_teacher_presence_asset_library(current: TeacherEntryUser):
    return await teacher_presence_assets_service.read_library(
        _teacher_id(current),
        actor_subject_id=_teacher_id(current),
    )


@router.get(
    "/projection",
    response_model=schemas.TeacherPresenceAssetLibraryProjection,
)
async def read_teacher_presence_projection(current: TeacherEntryUser):
    return await teacher_presence_assets_service.read_library(
        _teacher_id(current),
        actor_subject_id=_teacher_id(current),
    )


@router.post(
    "/{presence_asset_id}/select",
    response_model=schemas.TeacherPresenceAssetSelectionResponse,
)
async def select_teacher_presence_asset(
    presence_asset_id: UUID,
    current: TeacherEntryUser,
):
    try:
        return await teacher_presence_assets_service.select_asset(
            teacher_id=_teacher_id(current),
            presence_asset_id=str(presence_asset_id),
        )
    except teacher_presence_assets_service.TeacherPresenceAssetError as exc:
        _raise_presence_error(exc)


@router.patch(
    "/order",
    response_model=schemas.TeacherPresenceAssetLibraryProjection,
)
async def reorder_teacher_presence_asset_library(
    payload: schemas.TeacherPresenceAssetOrderRequest,
    current: TeacherEntryUser,
):
    try:
        return await teacher_presence_assets_service.reorder_library(
            teacher_id=_teacher_id(current),
            presence_asset_ids=[str(item) for item in payload.presence_asset_ids],
        )
    except teacher_presence_assets_service.TeacherPresenceAssetError as exc:
        _raise_presence_error(exc)


@router.post(
    "/activate",
    response_model=schemas.TeacherPresenceAssetActivationResponse,
)
async def activate_teacher_presence_asset(
    payload: schemas.TeacherPresenceAssetActivationRequest,
    current: TeacherEntryUser,
):
    try:
        return await teacher_presence_assets_service.activate(
            teacher_id=_teacher_id(current),
            presence_mode=payload.presence_mode,
            presence_asset_id=str(payload.presence_asset_id)
            if payload.presence_asset_id
            else None,
        )
    except teacher_presence_assets_service.TeacherPresenceAssetError as exc:
        _raise_presence_error(exc)


@router.delete(
    "/{presence_asset_id}",
    response_model=schemas.TeacherPresenceAssetDeletionResponse,
)
async def remove_teacher_presence_asset(
    presence_asset_id: UUID,
    current: TeacherEntryUser,
):
    try:
        return await teacher_presence_assets_service.remove_asset(
            teacher_id=_teacher_id(current),
            presence_asset_id=str(presence_asset_id),
        )
    except teacher_presence_assets_service.TeacherPresenceAssetError as exc:
        _raise_presence_error(exc)


@router.get(
    "/public/{teacher_id}",
    response_model=schemas.PublicSafeTeacherPresenceProjection,
)
async def read_public_safe_teacher_presence_projection(teacher_id: UUID):
    return await teacher_presence_assets_service.read_public_safe_projection(
        str(teacher_id),
    )


@router.get("/{presence_asset_id}/render", response_class=StreamingResponse)
async def render_teacher_presence_asset(
    presence_asset_id: UUID,
    request: Request,
) -> StreamingResponse:
    try:
        authorization = await teacher_presence_assets_service.authorize_render(
            presence_asset_id=str(presence_asset_id),
        )
        storage = storage_service.get_storage_service(authorization.storage_bucket)
        presigned = await storage.get_presigned_url(
            authorization.object_path,
            ttl=60,
            filename=authorization.filename,
            download=False,
        )
    except teacher_presence_assets_service.TeacherPresenceAssetError as exc:
        _raise_presence_error(exc)
    except storage_service.StorageObjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="presence_asset_render_unavailable",
        ) from exc
    except storage_service.StorageServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="presence_asset_render_unavailable",
        ) from exc

    request_headers: dict[str, str] = {}
    range_header = request.headers.get("range")
    if range_header:
        request_headers["Range"] = range_header

    client = httpx.AsyncClient(
        follow_redirects=True,
        timeout=storage_service.storage_http_timeout(),
        limits=storage_service.storage_http_limits(),
    )
    upstream_ctx = client.stream("GET", presigned.url, headers=request_headers)
    try:
        upstream = await upstream_ctx.__aenter__()
    except httpx.HTTPError as exc:
        await client.aclose()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="presence_asset_render_unavailable",
        ) from exc

    if upstream.status_code >= 400:
        status_code = upstream.status_code
        await upstream_ctx.__aexit__(None, None, None)
        await client.aclose()
        if status_code == status.HTTP_404_NOT_FOUND:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="presence_asset_render_unavailable",
            )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="presence_asset_render_unavailable",
        )

    async def _cleanup() -> None:
        await upstream_ctx.__aexit__(None, None, None)
        await client.aclose()

    async def _stream_upstream():
        try:
            async for chunk in upstream.aiter_bytes():
                yield chunk
        except httpx.HTTPError as exc:
            raise storage_service.StorageServiceError(
                "Teacher Presence Asset render stream failed"
            ) from exc

    headers = {
        "Accept-Ranges": upstream.headers.get("accept-ranges", "bytes"),
        "Cache-Control": "private, max-age=60",
        "X-Content-Type-Options": "nosniff",
    }
    for header_name in ("content-range", "content-length"):
        if header_name in upstream.headers:
            headers[header_name.title()] = upstream.headers[header_name]

    filename = Path(authorization.filename).name or "presence.jpg"
    headers["Content-Disposition"] = build_content_disposition(
        filename,
        disposition="inline",
    )

    return StreamingResponse(
        _stream_upstream(),
        status_code=upstream.status_code,
        media_type=authorization.content_type,
        headers=headers,
        background=BackgroundTask(_cleanup),
    )
