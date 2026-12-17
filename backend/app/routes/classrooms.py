from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime
import logging
import mimetypes
from pathlib import Path
import time
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from .. import schemas
from .. import auth as auth_module
from ..auth import AppEntryUser
from ..beta_route_dependencies import (
    build_beta_request_observation,
    runtime_segment_from_observation,
)
from ..repositories import audience_resolutions as audience_repo
from ..permissions import TeacherEntryUser
from ..schemas import gathering_conversations as gathering_conversation_schemas
from ..schemas import live_lesson_closure as live_lesson_closure_schemas
from ..services import (
    automatic_mask_owner_trial_service,
    audience_resolution_service,
    booking_calendar_projection_service,
    classroom_course_material_service,
    classroom_conversation_service,
    classroom_join_funnel_service,
    classroom_live_projection_service,
    classroom_notification_intent_service,
    classroom_next_gathering_service,
    classroom_provider_token_service,
    classroom_provider_webhook_service,
    classroom_projection_service,
    classroom_recording_control_service,
    classroom_replay_service,
    classroom_teacher_board_service,
    eligible_classroom_projection_service,
    gathering_audience_options_service,
    gathering_audience_preview,
    gathering_conversation_moderation_service,
    gathering_identity_service,
    home_entry_view_service,
    live_lesson_closure_window_service,
    live_conversation_moderation_delivery_service,
    live_conversation_socket_tickets,
    storage_service,
    studio_classroom_service,
    teacher_replay_preparation_service,
    teacher_replay_publication_service,
)
from ..utils.http_headers import build_content_disposition


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/classrooms", tags=["classrooms"])
studio_router = APIRouter(prefix="/studio/classrooms", tags=["studio"])
gathering_studio_router = APIRouter(prefix="/studio/gatherings", tags=["studio"])


@studio_router.get(
    "/{classroom_id}/video-effects/owner-trial",
    response_model=automatic_mask_owner_trial_service.AutomaticMaskOwnerTrialSurface,
)
async def read_automatic_mask_owner_trial(
    classroom_id: UUID, current: TeacherEntryUser, response: Response
):
    response.headers["Cache-Control"] = "no-store"
    return await automatic_mask_owner_trial_service.read_owner_trial(
        classroom_id=str(classroom_id), authenticated_subject_id=str(current["id"])
    )


def _legacy_replay_route_template(request: Request) -> str:
    route = request.scope.get("route")
    route_template = getattr(route, "path", None)
    if isinstance(route_template, str) and route_template:
        return route_template
    return "unresolved_legacy_replay_surface"


def _legacy_replay_retired_exception() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_410_GONE,
        detail=classroom_replay_service.LEGACY_REPLAY_SURFACE_RETIRED_REASON,
    )


async def _retire_legacy_app_replay_surface(
    request: Request,
    current: AppEntryUser,
) -> None:
    _ = current
    classroom_replay_service.record_legacy_replay_surface_quarantined(
        route_template=_legacy_replay_route_template(request),
        operation=request.method,
    )
    raise _legacy_replay_retired_exception()


async def _retire_legacy_teacher_replay_surface(
    request: Request,
    current: TeacherEntryUser,
) -> None:
    _ = current
    classroom_replay_service.record_legacy_replay_surface_quarantined(
        route_template=_legacy_replay_route_template(request),
        operation=request.method,
    )
    raise _legacy_replay_retired_exception()


LegacyAppReplayRetired = Annotated[
    None,
    Depends(_retire_legacy_app_replay_surface),
]
LegacyTeacherReplayRetired = Annotated[
    None,
    Depends(_retire_legacy_teacher_replay_surface),
]


@router.get(
    "/{classroom_id}/entry-view",
    response_model=schemas.ClassroomEntryView,
)
async def classroom_entry_view(
    classroom_id: UUID,
    current: AppEntryUser,
    request: Request,
) -> schemas.ClassroomEntryView:
    runtime_segment = runtime_segment_from_observation(
        build_beta_request_observation(request)
    ).value
    view = await classroom_projection_service.read_classroom_entry_view(
        str(classroom_id),
        user_id=str(current["id"]),
        subject_role=str(current.get("role") or ""),
        app_entry_allowed=True,
        runtime_segment=runtime_segment,
    )
    if view is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        )
    return view


@router.get(
    "/{classroom_id}/access",
    response_model=schemas.ClassroomAccessResponse,
)
async def classroom_access(
    classroom_id: UUID,
    current: AppEntryUser,
) -> schemas.ClassroomAccessResponse:
    evaluation = await classroom_projection_service.read_classroom_access(
        str(classroom_id),
        user_id=str(current["id"]),
        subject_role=str(current.get("role") or ""),
        app_entry_allowed=True,
    )
    if evaluation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        )
    course_group_id = evaluation.classroom.get("course_group_id")
    if course_group_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        )
    return schemas.ClassroomAccessResponse(
        classroom_id=evaluation.classroom["id"],
        course_group_id=course_group_id,
        access=evaluation.access,
    )


@router.get(
    "/{classroom_id}/teacher-board",
    response_model=schemas.ClassroomTeacherBoardProjection,
)
async def classroom_teacher_board(
    classroom_id: UUID,
    current: AppEntryUser,
) -> schemas.ClassroomTeacherBoardProjection:
    projection = await classroom_teacher_board_service.read_teacher_board_for_subject(
        str(classroom_id),
        user_id=str(current["id"]),
        subject_role=str(current.get("role") or ""),
        app_entry_allowed=True,
    )
    if projection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        )
    return projection


@router.get(
    "/{classroom_id}/next-gathering",
    response_model=schemas.ClassroomNextGatheringProjection,
)
async def classroom_next_gathering(
    classroom_id: UUID,
    current: AppEntryUser,
) -> schemas.ClassroomNextGatheringProjection:
    projection = await classroom_next_gathering_service.read_next_gathering_for_subject(
        str(classroom_id),
        user_id=str(current["id"]),
        subject_role=str(current.get("role") or ""),
        app_entry_allowed=True,
    )
    if projection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        )
    return projection


@router.get(
    "/{classroom_id}/live-state",
    response_model=schemas.ClassroomLiveProjection,
)
async def classroom_live_state(
    classroom_id: UUID,
    current: AppEntryUser,
) -> schemas.ClassroomLiveProjection:
    projection = await classroom_live_projection_service.read_live_state_for_subject(
        str(classroom_id),
        user_id=str(current["id"]),
        subject_role=str(current.get("role") or ""),
        app_entry_allowed=True,
    )
    if projection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        )
    return projection


@router.get("/live-invitations/mine")
async def registered_live_invitations(
    current: auth_module.CurrentUser, home: bool = False
):
    if home:
        return await home_entry_view_service.read_invited_home(str(current["id"]))
    rows = await audience_repo.registered_lesson_invitations(user_id=str(current["id"]))
    return {
        "invitations": [
            {
                key: row[key]
                for key in (
                    "gathering_id",
                    "classroom_id",
                    "title",
                    "scheduled_start_at",
                )
            }
            for row in rows
        ]
    }


async def _registered_lesson(gathering_id: UUID, current: auth_module.CurrentUser):
    row = await classroom_projection_service.read_invited_lesson(
        str(current["id"]), str(gathering_id)
    )
    if row is None:
        raise HTTPException(404, detail="lesson_invitation_not_found")
    return row


@router.get(
    "/live-invitations/{gathering_id}/entry-view",
    response_model=schemas.ClassroomEntryView,
)
async def invited_classroom_entry(
    request: Request,
    invitation: Annotated[dict, Depends(_registered_lesson)],
    current: auth_module.CurrentUser,
):
    segment = runtime_segment_from_observation(
        build_beta_request_observation(request)
    ).value
    view = await classroom_projection_service.invited_classroom_entry(
        invitation, str(current["id"]), segment
    )
    if view is None:
        raise HTTPException(404, detail="classroom_not_found")
    return view


@router.get(
    "/live-invitations/{gathering_id}/live-state",
    response_model=schemas.ClassroomLiveProjection,
)
async def invited_classroom_live_state(
    invitation: Annotated[dict, Depends(_registered_lesson)],
):
    return await classroom_projection_service.invited_live_state(invitation)


@router.post(
    "/live-invitations/{gathering_id}/socket-ticket",
    response_model=schemas.ClassroomLiveConversationSocketTicketResponse,
)
async def invited_socket_ticket(
    invitation: Annotated[dict, Depends(_registered_lesson)],
    current: auth_module.CurrentUser,
):
    return await classroom_live_conversation_socket_ticket(
        UUID(invitation["classroom_id"]), current
    )


@router.post(
    "/live-invitations/{gathering_id}/join-funnel",
    response_model=schemas.ClassroomLiveJoinFunnelAck,
)
async def invited_join_funnel(
    event: schemas.ClassroomLiveJoinFunnelEvent,
    invitation: Annotated[dict, Depends(_registered_lesson)],
    current: auth_module.CurrentUser,
):
    return await classroom_live_join_funnel(
        UUID(invitation["classroom_id"]), event, current
    )


@router.post(
    "/live-invitations/{gathering_id}/token",
    response_model=schemas.ClassroomProviderTokenResponse,
)
async def join_registered_live_invitation(
    gathering_id: UUID, current: auth_module.CurrentUser
):
    try:
        return await classroom_provider_token_service.issue_registered_lesson_token(
            str(gathering_id), user_id=str(current["id"])
        )
    except classroom_provider_token_service.ProviderTokenNotFoundError as exc:
        raise HTTPException(404, detail=str(exc)) from exc
    except classroom_provider_token_service.ProviderTokenDeniedError as exc:
        raise HTTPException(403, detail=str(exc)) from exc
    except classroom_provider_token_service.ProviderTokenUnavailableError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except classroom_provider_token_service.ProviderTokenConfigurationError as exc:
        raise HTTPException(503, detail=str(exc)) from exc


@router.post(
    "/{classroom_id}/live/token",
    response_model=schemas.ClassroomProviderTokenResponse,
)
async def classroom_live_provider_token(
    classroom_id: UUID,
    current: AppEntryUser,
) -> schemas.ClassroomProviderTokenResponse:
    try:
        return await classroom_provider_token_service.issue_provider_token_for_subject(
            str(classroom_id),
            user_id=str(current["id"]),
            subject_role=str(current.get("role") or ""),
        )
    except classroom_provider_token_service.ProviderTokenNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        ) from exc
    except classroom_provider_token_service.ProviderTokenDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "provider_token_denied",
        ) from exc
    except classroom_provider_token_service.ProviderTokenUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc) or "provider_token_unavailable",
        ) from exc
    except classroom_provider_token_service.ProviderTokenConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc) or "provider_token_failed_closed",
        ) from exc


_SOCKET_TICKET_RATE_LIMIT_WINDOW_SECONDS = 60
_SOCKET_TICKET_RATE_LIMIT_MAX_MINTS = 20
_socket_ticket_mints: defaultdict[str, deque[float]] = defaultdict(deque)


def _enforce_socket_ticket_rate_limit(subject_id: str) -> bool:
    bucket = _socket_ticket_mints[subject_id]
    now = time.monotonic()
    while bucket and now - bucket[0] > _SOCKET_TICKET_RATE_LIMIT_WINDOW_SECONDS:
        bucket.popleft()
    if len(bucket) >= _SOCKET_TICKET_RATE_LIMIT_MAX_MINTS:
        return False
    bucket.append(now)
    return True


@router.post(
    "/{classroom_id}/live/socket-ticket",
    response_model=schemas.ClassroomLiveConversationSocketTicketResponse,
)
async def classroom_live_conversation_socket_ticket(
    classroom_id: UUID,
    current: AppEntryUser,
) -> schemas.ClassroomLiveConversationSocketTicketResponse:
    if not _enforce_socket_ticket_rate_limit(str(current["id"])):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="socket_ticket_rate_limited",
        )
    expires_at = live_conversation_socket_tickets.ticket_expires_at()
    ticket = live_conversation_socket_tickets.create_conversation_socket_ticket(
        subject_id=str(current["id"]),
        classroom_id=str(classroom_id),
        expires_at=expires_at,
    )
    return schemas.ClassroomLiveConversationSocketTicketResponse(
        ticket=ticket,
        expires_at=expires_at,
    )


@router.post(
    "/{classroom_id}/live/join-funnel",
    response_model=schemas.ClassroomLiveJoinFunnelAck,
)
async def classroom_live_join_funnel(
    classroom_id: UUID,
    event: schemas.ClassroomLiveJoinFunnelEvent,
    current: AppEntryUser,
) -> schemas.ClassroomLiveJoinFunnelAck:
    try:
        classroom_join_funnel_service.record_join_funnel_event(
            classroom_id=str(classroom_id),
            subject_id=str(current["id"]),
            event=event,
        )
    except Exception:  # pragma: no cover - defence in depth around a logger
        logger.exception("classroom_live_join_funnel_ingest_failed")
    return schemas.ClassroomLiveJoinFunnelAck()


@router.post("/provider/livekit/webhook")
async def classroom_provider_livekit_webhook(request: Request) -> dict[str, object]:
    raw_body = await request.body()
    try:
        decision = await classroom_provider_webhook_service.ingest_livekit_webhook(
            raw_body=raw_body,
            authorization_header=request.headers.get("Authorization"),
        )
    except classroom_provider_webhook_service.ProviderWebhookSignatureError as exc:
        classroom_provider_webhook_service.capture_signature_rejection(
            str(exc) or exc.reason_code
        )
        raise HTTPException(
            status_code=exc.status_code,
            detail=str(exc) or exc.reason_code,
        ) from exc
    except classroom_provider_webhook_service.ProviderWebhookConfigError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=str(exc) or exc.reason_code,
        ) from exc
    except classroom_provider_webhook_service.ProviderWebhookConflictError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=str(exc) or exc.reason_code,
        ) from exc
    except classroom_provider_webhook_service.ProviderWebhookPayloadError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=str(exc) or exc.reason_code,
        ) from exc
    return {
        "status": decision.status,
        "queued": decision.queued,
        "reason_code": decision.reason_code,
    }


@router.get(
    "/{classroom_id}/course-material",
    response_model=schemas.ClassroomCourseMaterialProjection,
)
async def classroom_course_material(
    classroom_id: UUID,
    current: AppEntryUser,
) -> schemas.ClassroomCourseMaterialProjection:
    projection = (
        await classroom_course_material_service.read_course_material_for_subject(
            str(classroom_id),
            user_id=str(current["id"]),
            subject_role=str(current.get("role") or ""),
        )
    )
    if projection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        )
    return projection


@router.get(
    "/{classroom_id}/course-material/{material_id}/download",
    response_class=StreamingResponse,
)
async def classroom_course_material_download(
    classroom_id: UUID,
    material_id: UUID,
    request: Request,
    current: AppEntryUser,
) -> StreamingResponse:
    try:
        authorization = (
            await classroom_course_material_service.authorize_course_material_download(
                str(classroom_id),
                str(material_id),
                user_id=str(current["id"]),
                subject_role=str(current.get("role") or ""),
            )
        )
        presigned = (
            await classroom_course_material_service.sign_course_material_download(
                authorization
            )
        )
    except classroom_course_material_service.CourseMaterialNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="course_material_not_found",
        ) from exc
    except classroom_course_material_service.CourseMaterialForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "course_material_forbidden",
        ) from exc
    except classroom_course_material_service.CourseMaterialConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc) or "course_material_unavailable",
        ) from exc
    except storage_service.StorageObjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="course_material_file_missing",
        ) from exc
    except storage_service.StorageServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="course_material_storage_unavailable",
        ) from exc

    request_headers: dict[str, str] = {}
    if request.headers.get("range"):
        request_headers["Range"] = request.headers["range"]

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
            detail="course_material_storage_unavailable",
        ) from exc

    if upstream.status_code >= 400:
        status_code = upstream.status_code
        await upstream_ctx.__aexit__(None, None, None)
        await client.aclose()
        if status_code == status.HTTP_404_NOT_FOUND:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="course_material_file_missing",
            )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="course_material_storage_unavailable",
        )

    await classroom_course_material_service.record_course_material_download_initiated(
        authorization,
        user_id=str(current["id"]),
    )

    filename = authorization.filename or Path(authorization.storage_path).name
    media_type = upstream.headers.get("content-type")
    if not media_type:
        media_type = (
            mimetypes.guess_type(filename or "")[0] or "application/octet-stream"
        )
    response_headers = {
        "Accept-Ranges": upstream.headers.get("accept-ranges", "bytes"),
        "Cache-Control": f"private, max-age={max(0, int(presigned.expires_in))}",
        "Content-Disposition": build_content_disposition(
            filename,
            disposition="attachment",
        ),
        "X-Content-Type-Options": "nosniff",
    }
    for header_name in ("content-range", "content-length"):
        if header_name in upstream.headers:
            response_headers[header_name.title()] = upstream.headers[header_name]

    async def _cleanup() -> None:
        await upstream_ctx.__aexit__(None, None, None)
        await client.aclose()

    async def _stream_upstream():
        try:
            async for chunk in upstream.aiter_bytes():
                yield chunk
        except httpx.HTTPError as exc:
            raise storage_service.StorageServiceError(
                "Course Material storage stream failed"
            ) from exc

    return StreamingResponse(
        _stream_upstream(),
        status_code=upstream.status_code,
        media_type=media_type,
        headers=response_headers,
        background=BackgroundTask(_cleanup),
    )


@router.get(
    "/{classroom_id}/replay",
    response_model=schemas.ClassroomReplayProjection,
    include_in_schema=False,
)
async def classroom_replay(
    classroom_id: UUID,
    current: AppEntryUser,
) -> schemas.ClassroomReplayProjection:
    projection = await classroom_replay_service.read_quarantined_replay_for_subject(
        str(classroom_id),
        user_id=str(current["id"]),
        subject_role=str(current.get("role") or ""),
    )
    if projection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        )
    return projection


async def require_app_entry_or_replay_playback_token(
    request: Request,
    bearer: Annotated[str | None, Depends(auth_module.oauth2_optional_scheme)],
    current: Annotated[dict | None, Depends(auth_module.get_optional_user)],
    replay_token: str | None = None,
) -> dict | None:
    # CG.11.6-D AMENDMENT V §C.4. With the parameter present, entry is proven
    # below the route by the surface service (§C.3) — a media element can
    # carry no header — and this dependency answers None. Without it, the
    # bearer path is exactly what it was, in declared form: the optional
    # scheme and `get_optional_user` are sub-dependencies FastAPI resolves
    # itself, so overrides are honoured by the framework and never read here;
    # a missing bearer is refused by the strict scheme's own 401, a bearer
    # that resolves to no user by `get_current_user`'s own, and a resolved
    # user still passes `require_app_entry` exactly as before.
    if replay_token is not None:
        return None
    if bearer is None:
        await auth_module.oauth2_scheme(request)
    if current is None:
        current = await auth_module.get_current_user(request, bearer)
    return await auth_module.require_app_entry(current, request)


@router.get(
    "/{classroom_id}/replay/{replay_id}/media",
    include_in_schema=False,
)
async def classroom_replay_media(
    classroom_id: UUID,
    replay_id: UUID,
    current: Annotated[
        dict | None, Depends(require_app_entry_or_replay_playback_token)
    ],
    member: str | None = None,
    replay_token: str | None = None,
) -> Response:
    # CG.11.6 Part B (gate row 14): the retired read path is lifted for the
    # learner audience alone, in CG.11.3-T's precedent form. Auth,
    # eligibility, the delivery gate and ready-only composition all live in
    # the surface service; every refusal is a plain 404 so the media path
    # leaks nothing about why. The `member` query parameter is CG11-6D's
    # member step (§4.3 as §4.8 corrects it) on the same registered route
    # template: the whole gate is traversed once per member request.
    #
    # CG.11.6-D AMENDMENT V §C.4: the route also receives and forwards the
    # optional `replay_token` — and nothing else. Without the parameter the
    # bearer path is exactly what it was: the scheme's own 401 when no bearer
    # is present, the same app-entry enforcement when one is. With it, entry
    # is proven below the route by the surface service (§C.3); a media
    # element can carry no header, which is the parameter's whole reason.
    from ..services import learner_replay_surface_service

    user_id = None if current is None else str(current["id"])
    subject_role = None if current is None else str(current.get("role") or "")

    delivery = await learner_replay_surface_service.read_media_delivery_for_subject(
        classroom_id=str(classroom_id),
        replay_id=str(replay_id),
        user_id=user_id,
        subject_role=subject_role,
        member_reference=member,
        replay_token=replay_token,
    )
    if delivery is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        )
    return Response(content=delivery.body, media_type=delivery.content_type)


@router.get(
    "/{classroom_id}/conversation",
    response_model=schemas.ClassroomConversationProjection,
)
async def classroom_conversation(
    classroom_id: UUID,
    current: AppEntryUser,
) -> schemas.ClassroomConversationProjection:
    projection = await classroom_conversation_service.read_conversation_for_subject(
        str(classroom_id),
        user_id=str(current["id"]),
        subject_role=str(current.get("role") or ""),
    )
    if projection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        )
    return projection


@router.post(
    "/{classroom_id}/conversation/messages",
    response_model=schemas.ClassroomConversationMessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def classroom_post_conversation_message(
    classroom_id: UUID,
    payload: schemas.ClassroomConversationPostMessageRequest,
    current: AppEntryUser,
) -> schemas.ClassroomConversationMessageResponse:
    try:
        return await classroom_conversation_service.post_message(
            str(classroom_id),
            payload,
            user_id=str(current["id"]),
            subject_role=str(current.get("role") or ""),
        )
    except classroom_conversation_service.ConversationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        ) from exc
    except classroom_conversation_service.ConversationForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "conversation_forbidden",
        ) from exc


@router.post(
    "/{classroom_id}/conversation/read-state",
    response_model=schemas.ClassroomConversationReadStateResponse,
)
async def classroom_mark_conversation_read(
    classroom_id: UUID,
    payload: schemas.ClassroomConversationReadStateRequest,
    current: AppEntryUser,
) -> schemas.ClassroomConversationReadStateResponse:
    try:
        return await classroom_conversation_service.mark_read(
            str(classroom_id),
            payload,
            user_id=str(current["id"]),
            subject_role=str(current.get("role") or ""),
        )
    except classroom_conversation_service.ConversationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="conversation_message_not_found",
        ) from exc
    except classroom_conversation_service.ConversationForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "conversation_forbidden",
        ) from exc


@router.post(
    "/{classroom_id}/conversation/messages/{message_id}/delete",
    response_model=schemas.ClassroomConversationMessageResponse,
)
async def classroom_delete_own_conversation_message(
    classroom_id: UUID,
    message_id: UUID,
    payload: schemas.ClassroomConversationReasonRequest,
    current: AppEntryUser,
) -> schemas.ClassroomConversationMessageResponse:
    try:
        return await classroom_conversation_service.delete_own_message(
            str(classroom_id),
            str(message_id),
            payload,
            user_id=str(current["id"]),
            subject_role=str(current.get("role") or ""),
        )
    except classroom_conversation_service.ConversationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="conversation_message_not_found",
        ) from exc
    except classroom_conversation_service.ConversationForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "conversation_forbidden",
        ) from exc
    except classroom_conversation_service.ConversationConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc) or "invalid_conversation_message_transition",
        ) from exc


@studio_router.post(
    "",
    response_model=schemas.StudioClassroomCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def studio_create_classroom(
    payload: schemas.StudioClassroomCreateRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomCreateResponse:
    try:
        return await studio_classroom_service.create_classroom(
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        studio_classroom_service.ClassroomLessonCourseMismatchError,
        studio_classroom_service.ClassroomCourseFamilyMismatchError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="classroom_identity_mismatch",
        ) from exc
    except studio_classroom_service.ClassroomCourseFamilyAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="course_family_classroom_exists",
        ) from exc


@studio_router.get(
    "/booking-calendar",
    response_model=schemas.BookingCalendarProjection,
)
async def studio_booking_calendar_projection(
    current: TeacherEntryUser,
    view_mode: schemas.BookingCalendarViewMode = Query(...),
    range_start_at: datetime = Query(...),
    range_end_at: datetime = Query(...),
) -> schemas.BookingCalendarProjection:
    try:
        return await (
            booking_calendar_projection_service.read_booking_calendar_projection(
                teacher_id=str(current["id"]),
                view_mode=view_mode,
                range_start_at=range_start_at,
                range_end_at=range_end_at,
            )
        )
    except (
        booking_calendar_projection_service.BookingCalendarProjectionWindowError
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="invalid_booking_calendar_window",
        ) from exc


def _gathering_identity_error(exc: Exception) -> HTTPException:
    if isinstance(exc, gathering_identity_service.GatheringNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="gathering_not_found",
        )
    if isinstance(exc, gathering_identity_service.GatheringForbiddenError):
        return HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="teacher_gathering_forbidden",
        )
    if isinstance(exc, gathering_identity_service.GatheringConflictError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc) or "gathering_conflict",
        )
    if isinstance(exc, gathering_identity_service.GatheringValidationError):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc) or "invalid_gathering",
        )
    raise exc


def _audience_resolution_error(exc: Exception) -> HTTPException:
    if isinstance(exc, audience_resolution_service.AudienceResolutionNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc) or "audience_resolution_not_found",
        )
    if isinstance(exc, audience_resolution_service.AudienceResolutionForbiddenError):
        return HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="teacher_gathering_forbidden",
        )
    if isinstance(exc, audience_resolution_service.AudienceResolutionConflictError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc) or "audience_resolution_conflict",
        )
    if isinstance(exc, audience_resolution_service.AudienceResolutionValidationError):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc) or "invalid_audience_resolution",
        )
    raise exc


def _eligible_classroom_projection_error(exc: Exception) -> HTTPException:
    if isinstance(
        exc,
        eligible_classroom_projection_service.EligibleClassroomProjectionNotFoundError,
    ):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc) or "eligible_classroom_projection_not_found",
        )
    if isinstance(
        exc,
        eligible_classroom_projection_service.EligibleClassroomProjectionForbiddenError,
    ):
        return HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="teacher_gathering_forbidden",
        )
    if isinstance(
        exc,
        eligible_classroom_projection_service.EligibleClassroomProjectionConflictError,
    ):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc) or "eligible_classroom_projection_conflict",
        )
    raise exc


@gathering_studio_router.post(
    "",
    response_model=schemas.StudioGatheringIdentityMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def studio_create_gathering_identity(
    payload: schemas.StudioGatheringIdentityRequest,
    current: TeacherEntryUser,
) -> schemas.StudioGatheringIdentityMutationResponse:
    try:
        return await gathering_identity_service.create_gathering(
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        gathering_identity_service.GatheringConflictError,
        gathering_identity_service.GatheringValidationError,
    ) as exc:
        raise _gathering_identity_error(exc) from exc


@gathering_studio_router.get(
    "/{gathering_id}",
    response_model=schemas.StudioGatheringIdentityResponse,
)
async def studio_read_gathering_identity(
    gathering_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioGatheringIdentityResponse:
    try:
        return await gathering_identity_service.read_gathering(
            str(gathering_id),
            teacher_id=str(current["id"]),
        )
    except (
        gathering_identity_service.GatheringNotFoundError,
        gathering_identity_service.GatheringForbiddenError,
        gathering_identity_service.GatheringConflictError,
    ) as exc:
        raise _gathering_identity_error(exc) from exc


@gathering_studio_router.patch(
    "/{gathering_id}",
    response_model=schemas.StudioGatheringIdentityMutationResponse,
)
async def studio_update_gathering_identity(
    gathering_id: UUID,
    payload: schemas.StudioGatheringIdentityRequest,
    current: TeacherEntryUser,
) -> schemas.StudioGatheringIdentityMutationResponse:
    try:
        return await gathering_identity_service.update_gathering(
            str(gathering_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        gathering_identity_service.GatheringNotFoundError,
        gathering_identity_service.GatheringForbiddenError,
        gathering_identity_service.GatheringConflictError,
        gathering_identity_service.GatheringValidationError,
    ) as exc:
        raise _gathering_identity_error(exc) from exc


@gathering_studio_router.post(
    "/{gathering_id}/cancel",
    response_model=schemas.StudioGatheringIdentityMutationResponse,
)
async def studio_cancel_gathering_identity(
    gathering_id: UUID,
    payload: schemas.StudioGatheringCancelRequest,
    current: TeacherEntryUser,
) -> schemas.StudioGatheringIdentityMutationResponse:
    try:
        return await gathering_identity_service.cancel_gathering(
            str(gathering_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        gathering_identity_service.GatheringNotFoundError,
        gathering_identity_service.GatheringForbiddenError,
        gathering_identity_service.GatheringConflictError,
        gathering_identity_service.GatheringValidationError,
    ) as exc:
        raise _gathering_identity_error(exc) from exc


@gathering_studio_router.post(
    "/{gathering_id}/audience-resolution",
    response_model=schemas.StudioAudienceResolutionMutationResponse,
)
async def studio_resolve_gathering_audience(
    gathering_id: UUID,
    payload: schemas.StudioAudienceResolutionRequest,
    current: TeacherEntryUser,
) -> schemas.StudioAudienceResolutionMutationResponse:
    try:
        return await audience_resolution_service.resolve_audience(
            str(gathering_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        audience_resolution_service.AudienceResolutionNotFoundError,
        audience_resolution_service.AudienceResolutionForbiddenError,
        audience_resolution_service.AudienceResolutionConflictError,
        audience_resolution_service.AudienceResolutionValidationError,
    ) as exc:
        raise _audience_resolution_error(exc) from exc


@gathering_studio_router.get(
    "/{gathering_id}/audience-resolution",
    response_model=schemas.StudioAudienceResolutionResponse,
)
async def studio_read_gathering_audience_resolution(
    gathering_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioAudienceResolutionResponse:
    try:
        return await audience_resolution_service.read_resolution(
            str(gathering_id),
            teacher_id=str(current["id"]),
        )
    except (
        audience_resolution_service.AudienceResolutionNotFoundError,
        audience_resolution_service.AudienceResolutionForbiddenError,
    ) as exc:
        raise _audience_resolution_error(exc) from exc


@gathering_studio_router.get(
    "/{gathering_id}/eligible-classrooms",
    response_model=schemas.StudioEligibleClassroomProjectionResponse,
)
async def studio_read_gathering_eligible_classrooms(
    gathering_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioEligibleClassroomProjectionResponse:
    try:
        return await eligible_classroom_projection_service.read_projection(
            str(gathering_id),
            teacher_id=str(current["id"]),
        )
    except (
        eligible_classroom_projection_service.EligibleClassroomProjectionNotFoundError,
        eligible_classroom_projection_service.EligibleClassroomProjectionForbiddenError,
        eligible_classroom_projection_service.EligibleClassroomProjectionConflictError,
    ) as exc:
        raise _eligible_classroom_projection_error(exc) from exc




def _moderation_response(
    delivered: live_conversation_moderation_delivery_service.ModeratedMessageDelivery,
) -> gathering_conversation_schemas.GatheringConversationMessageResponse:
    """The acting teacher's own projection, unchanged by what delivery reached."""
    return delivered.moderated


def _gathering_conversation_moderation_error(exc: Exception) -> HTTPException:
    moderation = gathering_conversation_moderation_service
    if isinstance(exc, moderation.GatheringModerationNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc) or "gathering_conversation_message_not_found",
        )
    if isinstance(exc, moderation.GatheringModerationForbiddenError):
        return HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "gathering_conversation_moderation_forbidden",
        )
    if isinstance(exc, moderation.GatheringModerationConflictError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc) or "invalid_gathering_conversation_message_transition",
        )
    raise exc


@gathering_studio_router.post(
    "/{gathering_id}/conversation/messages/{message_id}/hide",
    response_model=gathering_conversation_schemas.GatheringConversationMessageResponse,
)
async def studio_hide_gathering_conversation_message(
    gathering_id: UUID,
    message_id: UUID,
    payload: gathering_conversation_schemas.GatheringConversationModerationRequest,
    current: TeacherEntryUser,
) -> gathering_conversation_schemas.GatheringConversationMessageResponse:
    try:
        return _moderation_response(
            await live_conversation_moderation_delivery_service.moderate_and_deliver_message(
                action=gathering_conversation_moderation_service.ACTION_HIDE,
                gathering_id=str(gathering_id),
                message_id=str(message_id),
                payload=payload,
                teacher_id=str(current["id"]),
            )
        )
    except (
        gathering_conversation_moderation_service.GatheringModerationNotFoundError,
        gathering_conversation_moderation_service.GatheringModerationForbiddenError,
        gathering_conversation_moderation_service.GatheringModerationConflictError,
    ) as exc:
        raise _gathering_conversation_moderation_error(exc) from exc


@gathering_studio_router.post(
    "/{gathering_id}/conversation/messages/{message_id}/restore",
    response_model=gathering_conversation_schemas.GatheringConversationMessageResponse,
)
async def studio_restore_gathering_conversation_message(
    gathering_id: UUID,
    message_id: UUID,
    payload: gathering_conversation_schemas.GatheringConversationModerationRequest,
    current: TeacherEntryUser,
) -> gathering_conversation_schemas.GatheringConversationMessageResponse:
    try:
        return _moderation_response(
            await live_conversation_moderation_delivery_service.moderate_and_deliver_message(
                action=gathering_conversation_moderation_service.ACTION_RESTORE,
                gathering_id=str(gathering_id),
                message_id=str(message_id),
                payload=payload,
                teacher_id=str(current["id"]),
            )
        )
    except (
        gathering_conversation_moderation_service.GatheringModerationNotFoundError,
        gathering_conversation_moderation_service.GatheringModerationForbiddenError,
        gathering_conversation_moderation_service.GatheringModerationConflictError,
    ) as exc:
        raise _gathering_conversation_moderation_error(exc) from exc


@gathering_studio_router.post(
    "/{gathering_id}/conversation/messages/{message_id}/redact",
    response_model=gathering_conversation_schemas.GatheringConversationMessageResponse,
)
async def studio_redact_gathering_conversation_message(
    gathering_id: UUID,
    message_id: UUID,
    payload: gathering_conversation_schemas.GatheringConversationModerationRequest,
    current: TeacherEntryUser,
) -> gathering_conversation_schemas.GatheringConversationMessageResponse:
    try:
        return _moderation_response(
            await live_conversation_moderation_delivery_service.moderate_and_deliver_message(
                action=gathering_conversation_moderation_service.ACTION_REDACT,
                gathering_id=str(gathering_id),
                message_id=str(message_id),
                payload=payload,
                teacher_id=str(current["id"]),
            )
        )
    except (
        gathering_conversation_moderation_service.GatheringModerationNotFoundError,
        gathering_conversation_moderation_service.GatheringModerationForbiddenError,
        gathering_conversation_moderation_service.GatheringModerationConflictError,
    ) as exc:
        raise _gathering_conversation_moderation_error(exc) from exc


@gathering_studio_router.post(
    "/{gathering_id}/conversation/messages/{message_id}/delete",
    response_model=gathering_conversation_schemas.GatheringConversationMessageResponse,
)
async def studio_delete_gathering_conversation_message(
    gathering_id: UUID,
    message_id: UUID,
    payload: gathering_conversation_schemas.GatheringConversationModerationRequest,
    current: TeacherEntryUser,
) -> gathering_conversation_schemas.GatheringConversationMessageResponse:
    try:
        return _moderation_response(
            await live_conversation_moderation_delivery_service.moderate_and_deliver_message(
                action=gathering_conversation_moderation_service.ACTION_DELETE,
                gathering_id=str(gathering_id),
                message_id=str(message_id),
                payload=payload,
                teacher_id=str(current["id"]),
            )
        )
    except (
        gathering_conversation_moderation_service.GatheringModerationNotFoundError,
        gathering_conversation_moderation_service.GatheringModerationForbiddenError,
        gathering_conversation_moderation_service.GatheringModerationConflictError,
    ) as exc:
        raise _gathering_conversation_moderation_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/sessions",
    response_model=schemas.StudioClassroomSessionCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def studio_create_classroom_session(
    classroom_id: UUID,
    payload: schemas.StudioClassroomSessionCreateRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomSessionCreateResponse:
    try:
        return await studio_classroom_service.create_scheduled_session(
            str(classroom_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except studio_classroom_service.ClassroomNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        ) from exc
    except studio_classroom_service.ClassroomArchivedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="classroom_archived",
        ) from exc
    except (
        studio_classroom_service.ClassroomCanonicalIdentityMissingError,
        studio_classroom_service.ClassroomCourseFamilyMismatchError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="classroom_identity_mismatch",
        ) from exc
    except studio_classroom_service.ClassroomScheduleValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="invalid_classroom_schedule",
        ) from exc


def _classroom_gathering_error(exc: Exception) -> HTTPException:
    if isinstance(exc, studio_classroom_service.ClassroomNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        )
    if isinstance(exc, studio_classroom_service.ClassroomGatheringNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_gathering_not_found",
        )
    if isinstance(exc, studio_classroom_service.ClassroomArchivedError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="classroom_archived",
        )
    if isinstance(
        exc,
        (
            studio_classroom_service.ClassroomCanonicalIdentityMissingError,
            studio_classroom_service.ClassroomCourseFamilyMismatchError,
        ),
    ):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="classroom_identity_mismatch",
        )
    if isinstance(exc, studio_classroom_service.ClassroomScheduleValidationError):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="invalid_classroom_gathering",
        )
    if isinstance(
        exc,
        studio_classroom_service.ClassroomAudienceConfirmationRequiredError,
    ):
        # 428: the request is well formed, it is the precondition that is
        # missing. Nothing is created without a confirmed audience.
        return HTTPException(
            status_code=status.HTTP_428_PRECONDITION_REQUIRED,
            detail="audience_confirmation_required",
        )
    if isinstance(
        exc,
        studio_classroom_service.ClassroomAudienceConfirmationMismatchError,
    ):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="audience_confirmation_invalid",
        )
    if isinstance(exc, studio_classroom_service.ClassroomAudienceConfirmationStaleError):
        # The audience moved between the preview and the save. Nothing is
        # created; she is handed the new picture and the difference so she can
        # confirm against what is true now.
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "audience_confirmation_stale",
                "audience": gathering_audience_options_service.preview_response(
                    exc.resolved
                ).model_dump(mode="json"),
                "difference": _audience_difference_payload(exc.difference),
            },
        )
    raise exc


def _audience_difference_payload(
    difference: gathering_audience_preview.AudienceDifference,
) -> dict[str, object]:
    def _classroom(
        classroom: gathering_audience_preview.AudiencePreviewClassroom,
    ) -> dict[str, object]:
        return {
            "classroom_id": classroom.classroom_id,
            "label": classroom.label,
        }

    def _learner(
        learner: gathering_audience_preview.AudienceLearnerDifference,
    ) -> dict[str, object]:
        return {
            "learner_subject_id": learner.learner_subject_id,
            "classrooms": [_classroom(item) for item in learner.classrooms],
        }

    return {
        "added_learners": [_learner(item) for item in difference.added_learners],
        "removed_learners": [_learner(item) for item in difference.removed_learners],
        "added_classrooms": [
            _classroom(item) for item in difference.added_classrooms
        ],
        "removed_classrooms": [
            _classroom(item) for item in difference.removed_classrooms
        ],
    }


@studio_router.get(
    "/{classroom_id}/gathering-audience-options",
    response_model=schemas.StudioGatheringAudienceOptionsResponse,
)
async def studio_read_gathering_audience_options(
    classroom_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioGatheringAudienceOptionsResponse:
    try:
        return await gathering_audience_options_service.read_options(
            classroom_id=str(classroom_id),
            teacher_id=str(current["id"]),
        )
    except (
        gathering_audience_options_service.GatheringAudienceOptionsNotFoundError,
        gathering_audience_options_service.GatheringAudienceOptionsForbiddenError,
        gathering_audience_options_service.GatheringAudienceOptionsConflictError,
    ) as exc:
        raise gathering_audience_options_service.error_to_http(exc) from exc


@studio_router.post(
    "/{classroom_id}/gathering-audience-preview",
    response_model=schemas.StudioGatheringAudiencePreviewResponse,
)
async def studio_preview_gathering_audience(
    classroom_id: UUID,
    payload: schemas.StudioGatheringAudiencePreviewRequest,
    current: TeacherEntryUser,
) -> schemas.StudioGatheringAudiencePreviewResponse:
    """What this selection will do, before it does it. Writes nothing."""
    try:
        return await gathering_audience_options_service.read_preview(
            classroom_id=str(classroom_id),
            payload=payload,
            teacher_id=str(current["id"]),
        )
    except (
        gathering_audience_options_service.GatheringAudienceOptionsNotFoundError,
        gathering_audience_options_service.GatheringAudienceOptionsForbiddenError,
        gathering_audience_options_service.GatheringAudienceOptionsConflictError,
        gathering_audience_preview.AudiencePreviewError,
    ) as exc:
        raise gathering_audience_options_service.error_to_http(exc) from exc


@studio_router.post(
    "/{classroom_id}/gatherings",
    response_model=schemas.StudioClassroomGatheringMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def studio_create_classroom_gathering(
    classroom_id: UUID,
    payload: schemas.StudioClassroomGatheringRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomGatheringMutationResponse:
    try:
        return await studio_classroom_service.create_gathering(
            str(classroom_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        studio_classroom_service.ClassroomNotFoundError,
        studio_classroom_service.ClassroomArchivedError,
        studio_classroom_service.ClassroomScheduleValidationError,
        studio_classroom_service.ClassroomCanonicalIdentityMissingError,
        studio_classroom_service.ClassroomCourseFamilyMismatchError,
        studio_classroom_service.ClassroomAudienceConfirmationRequiredError,
        studio_classroom_service.ClassroomAudienceConfirmationMismatchError,
        studio_classroom_service.ClassroomAudienceConfirmationStaleError,
    ) as exc:
        raise _classroom_gathering_error(exc) from exc


@studio_router.patch(
    "/{classroom_id}/gatherings/{gathering_id}",
    response_model=schemas.StudioClassroomGatheringMutationResponse,
)
async def studio_update_classroom_gathering(
    classroom_id: UUID,
    gathering_id: UUID,
    payload: schemas.StudioClassroomGatheringRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomGatheringMutationResponse:
    try:
        return await studio_classroom_service.update_gathering(
            str(classroom_id),
            str(gathering_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        studio_classroom_service.ClassroomGatheringNotFoundError,
        studio_classroom_service.ClassroomArchivedError,
        studio_classroom_service.ClassroomScheduleValidationError,
        studio_classroom_service.ClassroomCanonicalIdentityMissingError,
        studio_classroom_service.ClassroomCourseFamilyMismatchError,
        studio_classroom_service.ClassroomAudienceConfirmationRequiredError,
        studio_classroom_service.ClassroomAudienceConfirmationMismatchError,
        studio_classroom_service.ClassroomAudienceConfirmationStaleError,
    ) as exc:
        raise _classroom_gathering_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/gatherings/{gathering_id}/cancel",
    response_model=schemas.StudioClassroomGatheringMutationResponse,
)
async def studio_cancel_classroom_gathering(
    classroom_id: UUID,
    gathering_id: UUID,
    payload: schemas.StudioClassroomGatheringCancelRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomGatheringMutationResponse:
    try:
        return await studio_classroom_service.cancel_gathering(
            str(classroom_id),
            str(gathering_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        studio_classroom_service.ClassroomGatheringNotFoundError,
        studio_classroom_service.ClassroomArchivedError,
        studio_classroom_service.ClassroomScheduleValidationError,
        studio_classroom_service.ClassroomCanonicalIdentityMissingError,
        studio_classroom_service.ClassroomCourseFamilyMismatchError,
    ) as exc:
        raise _classroom_gathering_error(exc) from exc


def _classroom_live_lifecycle_error(exc: Exception) -> HTTPException:
    if isinstance(exc, studio_classroom_service.ClassroomGatheringNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_gathering_not_found",
        )
    if isinstance(exc, studio_classroom_service.ClassroomArchivedError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="classroom_archived",
        )
    if isinstance(exc, studio_classroom_service.ClassroomCourseFamilyMismatchError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="classroom_identity_mismatch",
        )
    if isinstance(exc, studio_classroom_service.ClassroomLiveTransitionError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="invalid_classroom_live_transition",
        )
    if isinstance(exc, studio_classroom_service.ClassroomLifecycleRequestConflictError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="classroom_lifecycle_request_conflict",
        )
    raise exc


def _classroom_recording_control_error(exc: Exception) -> HTTPException:
    if isinstance(
        exc, classroom_recording_control_service.RecordingControlNotFoundError
    ):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_gathering_not_found",
        )
    if isinstance(
        exc, classroom_recording_control_service.RecordingControlForbiddenError
    ):
        return HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="teacher_classroom_forbidden",
        )
    if isinstance(
        exc, classroom_recording_control_service.RecordingControlConflictError
    ):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc) or "invalid_recording_transition",
        )
    if isinstance(
        exc, classroom_recording_control_service.RecordingControlUnavailableError
    ):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc) or "recording_unavailable",
        )
    raise exc


@studio_router.post(
    "/{classroom_id}/gatherings/{gathering_id}/live/prepare",
    response_model=schemas.StudioClassroomLiveLifecycleActionResponse,
)
async def studio_prepare_classroom_live(
    classroom_id: UUID,
    gathering_id: UUID,
    payload: schemas.StudioClassroomLiveLifecycleActionRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomLiveLifecycleActionResponse:
    try:
        return await studio_classroom_service.prepare_live(
            str(classroom_id),
            str(gathering_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        studio_classroom_service.ClassroomGatheringNotFoundError,
        studio_classroom_service.ClassroomArchivedError,
        studio_classroom_service.ClassroomCourseFamilyMismatchError,
        studio_classroom_service.ClassroomLiveTransitionError,
        studio_classroom_service.ClassroomLifecycleRequestConflictError,
    ) as exc:
        raise _classroom_live_lifecycle_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/gatherings/{gathering_id}/live/start",
    response_model=schemas.StudioClassroomLiveLifecycleActionResponse,
)
async def studio_start_classroom_live(
    classroom_id: UUID,
    gathering_id: UUID,
    payload: schemas.StudioClassroomLiveLifecycleActionRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomLiveLifecycleActionResponse:
    try:
        return await studio_classroom_service.start_live(
            str(classroom_id),
            str(gathering_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        studio_classroom_service.ClassroomGatheringNotFoundError,
        studio_classroom_service.ClassroomArchivedError,
        studio_classroom_service.ClassroomCourseFamilyMismatchError,
        studio_classroom_service.ClassroomLiveTransitionError,
        studio_classroom_service.ClassroomLifecycleRequestConflictError,
    ) as exc:
        raise _classroom_live_lifecycle_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/gatherings/{gathering_id}/live/end",
    response_model=schemas.StudioClassroomLiveLifecycleActionResponse,
)
async def studio_end_classroom_live(
    classroom_id: UUID,
    gathering_id: UUID,
    payload: schemas.StudioClassroomLiveLifecycleActionRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomLiveLifecycleActionResponse:
    try:
        return await studio_classroom_service.end_live(
            str(classroom_id),
            str(gathering_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        studio_classroom_service.ClassroomGatheringNotFoundError,
        studio_classroom_service.ClassroomArchivedError,
        studio_classroom_service.ClassroomCourseFamilyMismatchError,
        studio_classroom_service.ClassroomLiveTransitionError,
        studio_classroom_service.ClassroomLifecycleRequestConflictError,
    ) as exc:
        raise _classroom_live_lifecycle_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/gatherings/{gathering_id}/live/abort",
    response_model=schemas.StudioClassroomLiveLifecycleActionResponse,
)
async def studio_abort_classroom_live(
    classroom_id: UUID,
    gathering_id: UUID,
    payload: schemas.StudioClassroomLiveLifecycleActionRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomLiveLifecycleActionResponse:
    try:
        return await studio_classroom_service.abort_live(
            str(classroom_id),
            str(gathering_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        studio_classroom_service.ClassroomGatheringNotFoundError,
        studio_classroom_service.ClassroomArchivedError,
        studio_classroom_service.ClassroomCourseFamilyMismatchError,
        studio_classroom_service.ClassroomLiveTransitionError,
        studio_classroom_service.ClassroomLifecycleRequestConflictError,
    ) as exc:
        raise _classroom_live_lifecycle_error(exc) from exc


@studio_router.get(
    "/{classroom_id}/gatherings/{gathering_id}/recording",
    response_model=schemas.StudioClassroomRecordingControlResponse,
)
async def studio_get_classroom_recording_control(
    classroom_id: UUID,
    gathering_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomRecordingControlResponse:
    try:
        return await classroom_recording_control_service.read_recording_control(
            classroom_id=str(classroom_id),
            gathering_id=str(gathering_id),
            teacher_id=str(current["id"]),
        )
    except (
        classroom_recording_control_service.RecordingControlNotFoundError,
        classroom_recording_control_service.RecordingControlForbiddenError,
        classroom_recording_control_service.RecordingControlConflictError,
        classroom_recording_control_service.RecordingControlUnavailableError,
    ) as exc:
        raise _classroom_recording_control_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/gatherings/{gathering_id}/recording/start",
    response_model=schemas.StudioClassroomRecordingControlResponse,
)
async def studio_start_classroom_recording(
    classroom_id: UUID,
    gathering_id: UUID,
    payload: schemas.StudioClassroomRecordingControlRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomRecordingControlResponse:
    try:
        return await classroom_recording_control_service.start_recording(
            classroom_id=str(classroom_id),
            gathering_id=str(gathering_id),
            payload=payload,
            teacher_id=str(current["id"]),
        )
    except (
        classroom_recording_control_service.RecordingControlNotFoundError,
        classroom_recording_control_service.RecordingControlForbiddenError,
        classroom_recording_control_service.RecordingControlConflictError,
        classroom_recording_control_service.RecordingControlUnavailableError,
    ) as exc:
        raise _classroom_recording_control_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/gatherings/{gathering_id}/recording/stop",
    response_model=schemas.StudioClassroomRecordingControlResponse,
)
async def studio_stop_classroom_recording(
    classroom_id: UUID,
    gathering_id: UUID,
    payload: schemas.StudioClassroomRecordingControlRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomRecordingControlResponse:
    try:
        return await classroom_recording_control_service.stop_recording(
            classroom_id=str(classroom_id),
            gathering_id=str(gathering_id),
            payload=payload,
            teacher_id=str(current["id"]),
        )
    except (
        classroom_recording_control_service.RecordingControlNotFoundError,
        classroom_recording_control_service.RecordingControlForbiddenError,
        classroom_recording_control_service.RecordingControlConflictError,
        classroom_recording_control_service.RecordingControlUnavailableError,
    ) as exc:
        raise _classroom_recording_control_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/gatherings/{gathering_id}/recording/retry",
    response_model=schemas.StudioClassroomRecordingControlResponse,
)
async def studio_retry_classroom_recording(
    classroom_id: UUID,
    gathering_id: UUID,
    payload: schemas.StudioClassroomRecordingControlRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomRecordingControlResponse:
    try:
        return await classroom_recording_control_service.retry_recording(
            classroom_id=str(classroom_id),
            gathering_id=str(gathering_id),
            payload=payload,
            teacher_id=str(current["id"]),
        )
    except (
        classroom_recording_control_service.RecordingControlNotFoundError,
        classroom_recording_control_service.RecordingControlForbiddenError,
        classroom_recording_control_service.RecordingControlConflictError,
        classroom_recording_control_service.RecordingControlUnavailableError,
    ) as exc:
        raise _classroom_recording_control_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/gatherings/{gathering_id}/recording/withdraw",
    response_model=schemas.StudioClassroomRecordingControlResponse,
)
async def studio_withdraw_classroom_recording(
    classroom_id: UUID,
    gathering_id: UUID,
    payload: schemas.StudioClassroomRecordingControlRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomRecordingControlResponse:
    try:
        return await classroom_recording_control_service.withdraw_recording(
            classroom_id=str(classroom_id),
            gathering_id=str(gathering_id),
            payload=payload,
            teacher_id=str(current["id"]),
        )
    except (
        classroom_recording_control_service.RecordingControlNotFoundError,
        classroom_recording_control_service.RecordingControlForbiddenError,
        classroom_recording_control_service.RecordingControlConflictError,
        classroom_recording_control_service.RecordingControlUnavailableError,
    ) as exc:
        raise _classroom_recording_control_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/teacher-board",
    response_model=schemas.StudioTeacherBoardPublishResponse,
)
async def studio_publish_teacher_board(
    classroom_id: UUID,
    payload: schemas.StudioTeacherBoardPublishRequest,
    current: TeacherEntryUser,
) -> schemas.StudioTeacherBoardPublishResponse:
    try:
        return await classroom_teacher_board_service.publish_teacher_board(
            str(classroom_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except classroom_teacher_board_service.TeacherBoardNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        ) from exc
    except classroom_teacher_board_service.TeacherBoardForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="teacher_board_forbidden",
        ) from exc


@studio_router.post(
    "/{classroom_id}/teacher-board/remove",
    response_model=schemas.StudioTeacherBoardRemoveResponse,
)
async def studio_remove_teacher_board(
    classroom_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioTeacherBoardRemoveResponse:
    try:
        return await classroom_teacher_board_service.remove_teacher_board(
            str(classroom_id),
            teacher_id=str(current["id"]),
        )
    except classroom_teacher_board_service.TeacherBoardNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        ) from exc
    except classroom_teacher_board_service.TeacherBoardForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="teacher_board_forbidden",
        ) from exc


@studio_router.post(
    "/{classroom_id}/course-material",
    response_model=schemas.StudioCourseMaterialPublishResponse,
)
async def studio_publish_course_material(
    classroom_id: UUID,
    payload: schemas.StudioCourseMaterialPublishRequest,
    current: TeacherEntryUser,
) -> schemas.StudioCourseMaterialPublishResponse:
    try:
        return await classroom_course_material_service.publish_course_material(
            str(classroom_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except classroom_course_material_service.CourseMaterialNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="course_material_not_found",
        ) from exc
    except classroom_course_material_service.CourseMaterialForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "course_material_forbidden",
        ) from exc
    except classroom_course_material_service.CourseMaterialConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc) or "course_material_unavailable",
        ) from exc


@studio_router.get(
    "/{classroom_id}/course-material",
    response_model=schemas.StudioCourseMaterialTeacherProjectionResponse,
)
async def studio_teacher_course_material(
    classroom_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioCourseMaterialTeacherProjectionResponse:
    try:
        projection = await classroom_course_material_service.read_teacher_course_material_projection(
            str(classroom_id),
            teacher_id=str(current["id"]),
        )
        return schemas.StudioCourseMaterialTeacherProjectionResponse(
            course_material=projection
        )
    except classroom_course_material_service.CourseMaterialNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="course_material_not_found",
        ) from exc
    except classroom_course_material_service.CourseMaterialForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "course_material_forbidden",
        ) from exc


@studio_router.post(
    "/{classroom_id}/course-material/upload-url",
    response_model=schemas.StudioCourseMaterialUploadUrlResponse,
)
async def studio_course_material_upload_url(
    classroom_id: UUID,
    payload: schemas.StudioCourseMaterialUploadUrlRequest,
    current: TeacherEntryUser,
) -> schemas.StudioCourseMaterialUploadUrlResponse:
    try:
        return await classroom_course_material_service.create_course_material_upload_target(
            str(classroom_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except classroom_course_material_service.CourseMaterialNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="course_material_not_found",
        ) from exc
    except classroom_course_material_service.CourseMaterialForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "course_material_forbidden",
        ) from exc
    except classroom_course_material_service.CourseMaterialConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc) or "course_material_upload_unavailable",
        ) from exc


@studio_router.patch(
    "/{classroom_id}/course-material/{material_id}",
    response_model=schemas.StudioCourseMaterialTeacherProjectionResponse,
)
async def studio_update_course_material(
    classroom_id: UUID,
    material_id: UUID,
    payload: schemas.StudioCourseMaterialUpdateRequest,
    current: TeacherEntryUser,
) -> schemas.StudioCourseMaterialTeacherProjectionResponse:
    try:
        return await classroom_course_material_service.update_course_material(
            str(classroom_id),
            str(material_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except classroom_course_material_service.CourseMaterialNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="course_material_not_found",
        ) from exc
    except classroom_course_material_service.CourseMaterialForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "course_material_forbidden",
        ) from exc
    except classroom_course_material_service.CourseMaterialConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc) or "course_material_unavailable",
        ) from exc


@studio_router.post(
    "/{classroom_id}/course-material/{material_id}/hide",
    response_model=schemas.StudioCourseMaterialTeacherProjectionResponse,
)
async def studio_hide_course_material(
    classroom_id: UUID,
    material_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioCourseMaterialTeacherProjectionResponse:
    try:
        return await classroom_course_material_service.hide_course_material(
            str(classroom_id),
            str(material_id),
            teacher_id=str(current["id"]),
        )
    except classroom_course_material_service.CourseMaterialNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="course_material_not_found",
        ) from exc
    except classroom_course_material_service.CourseMaterialForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "course_material_forbidden",
        ) from exc
    except classroom_course_material_service.CourseMaterialConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc) or "course_material_unavailable",
        ) from exc


@studio_router.post(
    "/{classroom_id}/course-material/{material_id}/archive",
    response_model=schemas.StudioCourseMaterialTeacherProjectionResponse,
)
async def studio_archive_course_material(
    classroom_id: UUID,
    material_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioCourseMaterialTeacherProjectionResponse:
    try:
        return await classroom_course_material_service.archive_course_material(
            str(classroom_id),
            str(material_id),
            teacher_id=str(current["id"]),
        )
    except classroom_course_material_service.CourseMaterialNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="course_material_not_found",
        ) from exc
    except classroom_course_material_service.CourseMaterialForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "course_material_forbidden",
        ) from exc


@studio_router.get(
    "/{classroom_id}/gatherings/{gathering_id}/replay-preparation",
    response_model=schemas.StudioTeacherReplayPreparationResponse,
    include_in_schema=False,
)
async def studio_teacher_replay_preparation(
    classroom_id: UUID,
    gathering_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioTeacherReplayPreparationResponse:
    """CG.11.3-T-b — how far a finished recording has travelled.

    One read, no writes, and no error translation: an unknown Gathering, one
    without a Recording, and one belonging to another course family all reach
    the same silence rather than three distinguishable answers.
    """

    return await teacher_replay_preparation_service.read_preparation(
        origin_classroom_id=str(classroom_id),
        gathering_id=str(gathering_id),
        teacher_subject_id=str(current["id"]),
    )


@studio_router.get(
    "/{classroom_id}/replays",
    response_model=schemas.StudioReplayTeacherProjectionResponse,
    include_in_schema=False,
)
async def studio_replay_publication_projection(
    classroom_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioReplayTeacherProjectionResponse:
    try:
        return await teacher_replay_publication_service.read_teacher_replay_surface(
            origin_classroom_id=str(classroom_id),
            teacher_subject_id=str(current["id"]),
        )
    except classroom_replay_service.ReplayNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc) or "replay_not_found",
        ) from exc
    except classroom_replay_service.ReplayForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "replay_forbidden",
        ) from exc


def _teacher_replay_decision_error(exc: Exception) -> HTTPException:

    if isinstance(exc, teacher_replay_publication_service.TeacherReplaySurfaceDisabledError):
        return _legacy_replay_retired_exception()
    if isinstance(exc, teacher_replay_publication_service.TeacherReplayNotInClassroomError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=teacher_replay_publication_service.REPLAY_NOT_IN_CLASSROOM_REASON,
        )
    if isinstance(exc, teacher_replay_publication_service.TeacherReplayDecisionRefusedError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=exc.reason_code,
        )
    if isinstance(exc, teacher_replay_publication_service.TeacherReplayActionWithdrawnError):
        return HTTPException(
            status_code=status.HTTP_410_GONE,
            detail=teacher_replay_publication_service.ACTION_WITHDRAWN_MESSAGE,
        )
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="teacher_replay_publication_failed",
    )


async def _studio_replay_decision(
    decision: str,
    classroom_id: UUID,
    replay_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioReplayTeacherProjectionResponse:
    action = getattr(teacher_replay_publication_service, f"{decision}_replay")
    try:
        return await action(
            replay_id=str(replay_id),
            origin_classroom_id=str(classroom_id),
            teacher_subject_id=str(current["id"]),
        )
    except classroom_replay_service.ReplayNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc) or "replay_not_found",
        ) from exc
    except classroom_replay_service.ReplayForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "replay_forbidden",
        ) from exc
    except teacher_replay_publication_service.TeacherReplayPublicationError as exc:
        raise _teacher_replay_decision_error(exc) from exc


# `POST /{classroom_id}/replays` is NOT lifted by CG.11.3-T, and the reason is
# recorded rather than worked around.  §4.8 requires it to stop raising `410` and
# call `publish_replay`, and §11 requirement 7 binds all three action routes to
# translate a **path** `replay_id`.  This route carries no `replay_id` in its
# path: it is the legacy create-and-publish route, and its body
# (`StudioReplayPublishRequest`) carries `recording_artifact_id` plus a required
# `title` that §5 forbids this phase from writing anywhere.  There is no way to
# satisfy §4.8 for this route without either changing its path, adding a request
# schema, or silently discarding a title the caller sent.  All three are outside
# what this phase was authorized to do, so the route stays quarantined and the
# conflict is reported.
@studio_router.post(
    "/{classroom_id}/replays",
    response_model=schemas.StudioReplayPublishResponse,
    include_in_schema=False,
)
async def studio_publish_replay(
    classroom_id: UUID,
    _retired: LegacyTeacherReplayRetired,
) -> None:
    _ = (classroom_id, _retired)
    raise _legacy_replay_retired_exception()


@studio_router.post(
    "/{classroom_id}/replays/{replay_id}/hide",
    response_model=schemas.StudioReplayTeacherProjectionResponse,
    include_in_schema=False,
)
async def studio_hide_replay(
    classroom_id: UUID,
    replay_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioReplayTeacherProjectionResponse:
    return await _studio_replay_decision("hide", classroom_id, replay_id, current)


@studio_router.post(
    "/{classroom_id}/replays/{replay_id}/archive",
    response_model=schemas.StudioReplayTeacherProjectionResponse,
    include_in_schema=False,
)
async def studio_archive_replay(
    classroom_id: UUID,
    replay_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioReplayTeacherProjectionResponse:
    return await _studio_replay_decision("archive", classroom_id, replay_id, current)


@studio_router.post(
    "/{classroom_id}/replays/{replay_id}/publish",
    response_model=schemas.StudioReplayTeacherProjectionResponse,
    include_in_schema=False,
)
async def studio_publish_replay_action(
    classroom_id: UUID,
    replay_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioReplayTeacherProjectionResponse:
    return await _studio_replay_decision("publish", classroom_id, replay_id, current)


@studio_router.post(
    "/{classroom_id}/replays/{replay_id}/remove",
    response_model=schemas.StudioReplayTeacherProjectionResponse,
    include_in_schema=False,
)
async def studio_remove_replay_action(
    classroom_id: UUID,
    replay_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioReplayTeacherProjectionResponse:
    return await _studio_replay_decision("remove", classroom_id, replay_id, current)


def _conversation_action_error(exc: Exception) -> HTTPException:
    if isinstance(exc, classroom_conversation_service.ConversationNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="conversation_message_not_found",
        )
    if isinstance(exc, classroom_conversation_service.ConversationForbiddenError):
        return HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "conversation_forbidden",
        )
    if isinstance(exc, classroom_conversation_service.ConversationConflictError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc) or "invalid_conversation_message_transition",
        )
    raise exc


def _classroom_notification_intent_error(exc: Exception) -> HTTPException:
    if isinstance(
        exc, classroom_notification_intent_service.NotificationIntentNotFoundError
    ):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc) or "notification_intent_not_found",
        )
    if isinstance(
        exc, classroom_notification_intent_service.NotificationIntentForbiddenError
    ):
        return HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "teacher_classroom_forbidden",
        )
    if isinstance(
        exc, classroom_notification_intent_service.NotificationIntentConflictError
    ):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc) or "notification_intent_conflict",
        )
    if isinstance(
        exc, classroom_notification_intent_service.NotificationIntentUnavailableError
    ):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc) or "notification_intent_unavailable",
        )
    raise exc


@studio_router.get(
    "/{classroom_id}/notifications",
    response_model=schemas.StudioClassroomNotificationIntentResponse,
)
async def studio_classroom_notification_intents(
    classroom_id: UUID,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomNotificationIntentResponse:
    try:
        return await classroom_notification_intent_service.read_notification_intents(
            str(classroom_id),
            teacher_id=str(current["id"]),
        )
    except (
        classroom_notification_intent_service.NotificationIntentNotFoundError,
        classroom_notification_intent_service.NotificationIntentForbiddenError,
        classroom_notification_intent_service.NotificationIntentConflictError,
        classroom_notification_intent_service.NotificationIntentUnavailableError,
    ) as exc:
        raise _classroom_notification_intent_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/notifications",
    response_model=schemas.StudioClassroomNotificationIntentResponse,
)
async def studio_submit_classroom_notification_intent(
    classroom_id: UUID,
    payload: schemas.StudioClassroomNotificationIntentRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomNotificationIntentResponse:
    try:
        return await classroom_notification_intent_service.submit_notification_intent(
            str(classroom_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        classroom_notification_intent_service.NotificationIntentNotFoundError,
        classroom_notification_intent_service.NotificationIntentForbiddenError,
        classroom_notification_intent_service.NotificationIntentConflictError,
        classroom_notification_intent_service.NotificationIntentUnavailableError,
    ) as exc:
        raise _classroom_notification_intent_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/notifications/{intent_id}/cancel",
    response_model=schemas.StudioClassroomNotificationIntentResponse,
)
async def studio_cancel_classroom_notification_intent(
    classroom_id: UUID,
    intent_id: UUID,
    payload: schemas.StudioClassroomNotificationIntentCancelRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomNotificationIntentResponse:
    try:
        return await classroom_notification_intent_service.cancel_notification_intent(
            str(classroom_id),
            str(intent_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        classroom_notification_intent_service.NotificationIntentNotFoundError,
        classroom_notification_intent_service.NotificationIntentForbiddenError,
        classroom_notification_intent_service.NotificationIntentConflictError,
        classroom_notification_intent_service.NotificationIntentUnavailableError,
    ) as exc:
        raise _classroom_notification_intent_error(exc) from exc


@studio_router.get(
    "/{classroom_id}/conversation",
    response_model=schemas.ClassroomConversationProjection,
)
async def studio_classroom_conversation(
    classroom_id: UUID,
    current: TeacherEntryUser,
) -> schemas.ClassroomConversationProjection:
    projection = await classroom_conversation_service.read_conversation_for_subject(
        str(classroom_id),
        user_id=str(current["id"]),
        subject_role="teacher",
    )
    if projection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        )
    return projection


@studio_router.post(
    "/{classroom_id}/conversation/messages",
    response_model=schemas.ClassroomConversationMessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def studio_post_conversation_message(
    classroom_id: UUID,
    payload: schemas.ClassroomConversationPostMessageRequest,
    current: TeacherEntryUser,
) -> schemas.ClassroomConversationMessageResponse:
    try:
        return await classroom_conversation_service.post_message(
            str(classroom_id),
            payload,
            user_id=str(current["id"]),
            subject_role="teacher",
        )
    except classroom_conversation_service.ConversationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_not_found",
        ) from exc
    except (
        classroom_conversation_service.ConversationForbiddenError,
        classroom_conversation_service.ConversationConflictError,
    ) as exc:
        raise _conversation_action_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/conversation/messages/{message_id}/hide",
    response_model=schemas.ClassroomConversationMessageResponse,
)
async def studio_hide_conversation_message(
    classroom_id: UUID,
    message_id: UUID,
    payload: schemas.ClassroomConversationReasonRequest,
    current: TeacherEntryUser,
) -> schemas.ClassroomConversationMessageResponse:
    try:
        return await classroom_conversation_service.hide_message(
            str(classroom_id),
            str(message_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        classroom_conversation_service.ConversationNotFoundError,
        classroom_conversation_service.ConversationForbiddenError,
        classroom_conversation_service.ConversationConflictError,
    ) as exc:
        raise _conversation_action_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/conversation/messages/{message_id}/restore",
    response_model=schemas.ClassroomConversationMessageResponse,
)
async def studio_restore_conversation_message(
    classroom_id: UUID,
    message_id: UUID,
    payload: schemas.ClassroomConversationReasonRequest,
    current: TeacherEntryUser,
) -> schemas.ClassroomConversationMessageResponse:
    try:
        return await classroom_conversation_service.restore_message(
            str(classroom_id),
            str(message_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        classroom_conversation_service.ConversationNotFoundError,
        classroom_conversation_service.ConversationForbiddenError,
        classroom_conversation_service.ConversationConflictError,
    ) as exc:
        raise _conversation_action_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/conversation/messages/{message_id}/redact",
    response_model=schemas.ClassroomConversationMessageResponse,
)
async def studio_redact_conversation_message(
    classroom_id: UUID,
    message_id: UUID,
    payload: schemas.ClassroomConversationReasonRequest,
    current: TeacherEntryUser,
) -> schemas.ClassroomConversationMessageResponse:
    try:
        return await classroom_conversation_service.redact_message(
            str(classroom_id),
            str(message_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        classroom_conversation_service.ConversationNotFoundError,
        classroom_conversation_service.ConversationForbiddenError,
        classroom_conversation_service.ConversationConflictError,
    ) as exc:
        raise _conversation_action_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/conversation/messages/{message_id}/pin",
    response_model=schemas.ClassroomConversationMessageResponse,
)
async def studio_pin_conversation_message(
    classroom_id: UUID,
    message_id: UUID,
    payload: schemas.ClassroomConversationReasonRequest,
    current: TeacherEntryUser,
) -> schemas.ClassroomConversationMessageResponse:
    try:
        return await classroom_conversation_service.pin_message(
            str(classroom_id),
            str(message_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        classroom_conversation_service.ConversationNotFoundError,
        classroom_conversation_service.ConversationForbiddenError,
        classroom_conversation_service.ConversationConflictError,
    ) as exc:
        raise _conversation_action_error(exc) from exc


@studio_router.post(
    "/{classroom_id}/conversation/messages/{message_id}/unpin",
    response_model=schemas.ClassroomConversationMessageResponse,
)
async def studio_unpin_conversation_message(
    classroom_id: UUID,
    message_id: UUID,
    payload: schemas.ClassroomConversationReasonRequest,
    current: TeacherEntryUser,
) -> schemas.ClassroomConversationMessageResponse:
    try:
        return await classroom_conversation_service.unpin_message(
            str(classroom_id),
            str(message_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        classroom_conversation_service.ConversationNotFoundError,
        classroom_conversation_service.ConversationForbiddenError,
        classroom_conversation_service.ConversationConflictError,
    ) as exc:
        raise _conversation_action_error(exc) from exc


def _classroom_lifecycle_action_error(exc: Exception) -> HTTPException:
    if isinstance(exc, studio_classroom_service.ClassroomSessionNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="classroom_session_not_found",
        )
    if isinstance(exc, studio_classroom_service.ClassroomArchivedError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="classroom_archived",
        )
    if isinstance(exc, studio_classroom_service.ClassroomSessionTransitionError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="invalid_classroom_session_transition",
        )
    if isinstance(
        exc,
        (
            studio_classroom_service.ClassroomCanonicalIdentityMissingError,
            studio_classroom_service.ClassroomCourseFamilyMismatchError,
        ),
    ):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="classroom_identity_mismatch",
        )
    if isinstance(
        exc,
        studio_classroom_service.ClassroomLifecycleRequestConflictError,
    ):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="classroom_lifecycle_request_conflict",
        )
    raise exc


@studio_router.post(
    "/sessions/{session_id}/start",
    response_model=schemas.StudioClassroomSessionLifecycleActionResponse,
)
async def studio_start_classroom_session(
    session_id: UUID,
    payload: schemas.StudioClassroomSessionLifecycleActionRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomSessionLifecycleActionResponse:
    try:
        return await studio_classroom_service.start_session(
            str(session_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        studio_classroom_service.ClassroomSessionNotFoundError,
        studio_classroom_service.ClassroomArchivedError,
        studio_classroom_service.ClassroomSessionTransitionError,
        studio_classroom_service.ClassroomLifecycleRequestConflictError,
    ) as exc:
        raise _classroom_lifecycle_action_error(exc) from exc


@studio_router.post(
    "/sessions/{session_id}/end",
    response_model=schemas.StudioClassroomSessionLifecycleActionResponse,
)
async def studio_end_classroom_session(
    session_id: UUID,
    payload: schemas.StudioClassroomSessionLifecycleActionRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomSessionLifecycleActionResponse:
    try:
        return await studio_classroom_service.end_session(
            str(session_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        studio_classroom_service.ClassroomSessionNotFoundError,
        studio_classroom_service.ClassroomArchivedError,
        studio_classroom_service.ClassroomSessionTransitionError,
        studio_classroom_service.ClassroomLifecycleRequestConflictError,
    ) as exc:
        raise _classroom_lifecycle_action_error(exc) from exc


@studio_router.post(
    "/sessions/{session_id}/cancel",
    response_model=schemas.StudioClassroomSessionLifecycleActionResponse,
)
async def studio_cancel_classroom_session(
    session_id: UUID,
    payload: schemas.StudioClassroomSessionLifecycleActionRequest,
    current: TeacherEntryUser,
) -> schemas.StudioClassroomSessionLifecycleActionResponse:
    try:
        return await studio_classroom_service.cancel_session(
            str(session_id),
            payload,
            teacher_id=str(current["id"]),
        )
    except (
        studio_classroom_service.ClassroomSessionNotFoundError,
        studio_classroom_service.ClassroomArchivedError,
        studio_classroom_service.ClassroomSessionTransitionError,
        studio_classroom_service.ClassroomLifecycleRequestConflictError,
    ) as exc:
        raise _classroom_lifecycle_action_error(exc) from exc




@gathering_studio_router.get(
    "/{gathering_id}/closure-window",
    response_model=live_lesson_closure_schemas.ClosureWindowResponse,
)
async def studio_read_closure_window(
    gathering_id: UUID,
    current: TeacherEntryUser,
) -> live_lesson_closure_schemas.ClosureWindowResponse:
    try:
        return await live_lesson_closure_window_service.read_closure_window(
            gathering_id=str(gathering_id),
            subject_id=str(current["id"]),
        )
    except live_lesson_closure_window_service.ClosureWindowForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "closure_window_forbidden",
        ) from exc


@gathering_studio_router.post(
    "/{gathering_id}/closure-window/open",
    response_model=live_lesson_closure_schemas.ClosureWindowResponse,
)
async def studio_open_closure_window(
    gathering_id: UUID,
    current: TeacherEntryUser,
) -> live_lesson_closure_schemas.ClosureWindowResponse:
    try:
        return await live_lesson_closure_window_service.open_closure_window(
            gathering_id=str(gathering_id),
            subject_id=str(current["id"]),
        )
    except live_lesson_closure_window_service.ClosureWindowForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "closure_window_forbidden",
        ) from exc


@gathering_studio_router.post(
    "/{gathering_id}/closure-window/save",
    response_model=live_lesson_closure_schemas.ClosureWindowSaveResponse,
)
async def studio_save_closure_window(
    gathering_id: UUID,
    payload: live_lesson_closure_schemas.ClosureWindowSaveRequest,
    current: TeacherEntryUser,
) -> live_lesson_closure_schemas.ClosureWindowSaveResponse:
    """Save the teacher's answer and complete the closure sequence.

    An empty `saved_message_ids` is a legitimate answer and is exactly what
    dismissing the window submits: `LLCA` §3.5 makes preserving nothing the
    default. There is no confirmation step and no second chance.
    """
    try:
        return await live_lesson_closure_window_service.save_closure_window(
            gathering_id=str(gathering_id),
            subject_id=str(current["id"]),
            saved_message_ids=[str(value) for value in payload.saved_message_ids],
        )
    except live_lesson_closure_window_service.ClosureWindowForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc) or "closure_window_forbidden",
        ) from exc
    except live_lesson_closure_window_service.ClosureWindowEmptySaveError as exc:
        # No surface produces this. Refused rather than run, because running it
        # would remove the conversation immediately on an intent nobody
        # expressed.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc) or "closure_window_save_carries_no_messages",
        ) from exc
    except ValueError as exc:
        # The act refuses a save set it cannot place rather than removing
        # anything. The contents survive and the window is retryable.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc) or "closure_window_save_unresolved",
        ) from exc
