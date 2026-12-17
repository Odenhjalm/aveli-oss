from typing import Any

from fastapi import APIRouter, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from .. import schemas
from ..auth import AppEntryUser
from ..middleware.request_context import PAYLOAD_BYTES_HEADER
from ..services import home_audio_service
from ..services import home_entry_view_observability
from ..services import home_entry_view_service
from ..services import studio_home_player_text_catalog

router = APIRouter(prefix="/home", tags=["home"])


@router.get(
    "/entry-view",
    response_model=schemas.HomeEntryViewResponse,
)
async def home_entry_view(
    current: AppEntryUser,
) -> schemas.HomeEntryViewResponse:
    payload = await home_entry_view_service.read_home_entry_view(
        str(current["id"]),
        subject_role=str(current.get("role") or ""),
    )
    _emit_home_entry_view_payload_profile(payload)
    return payload


@router.get(
    "/audio",
    response_model=schemas.HomeAudioFeedResponse,
)
async def home_audio_feed(
    current: AppEntryUser,
    request: Request,
    response: Response,
    limit: int = Query(default=30, ge=1, le=50),
):
    observability = home_audio_service.HomeAudioObservability(
        backend_request_id=str(getattr(request.state, "request_id", "") or "").strip()
        or None,
        startup_trace_id=str(
            getattr(request.state, "startup_trace_id", "") or ""
        ).strip()
        or None,
    )
    items = await home_audio_service.list_home_audio_media(
        str(current["id"]),
        limit=limit,
        observability=observability,
    )
    text_bundle = studio_home_player_text_catalog.build_home_audio_runtime_text_bundle()
    serialization_started_at = observability.mark()
    payload = schemas.HomeAudioFeedResponse(
        items=[schemas.HomeAudioItem(**item) for item in items],
        homeplayer_logo=schemas.HomePlayerLogoSet(
            **home_audio_service.build_homeplayer_logo_payload()
        ),
        text_bundle={
            text_id: schemas.HomePlayerCatalogTextValue(**entry)
            for text_id, entry in text_bundle.items()
        },
    )
    payload_bytes = _json_response_body_size(payload)
    response.headers[PAYLOAD_BYTES_HEADER] = str(payload_bytes)
    item_count = len(payload.items)
    ready_item_count = sum(
        1
        for item in payload.items
        if item.media.state.strip().lower() == "ready" and bool(item.media.resolved_url)
    )
    observability.emit(
        "home_audio.serialization_complete",
        phase="serialization",
        duration_ms=observability.duration_ms(serialization_started_at),
        fields={
            "item_count": item_count,
            "ready_item_count": ready_item_count,
            "payload_bytes": payload_bytes,
        },
    )
    observability.emit_response_complete(
        item_count=item_count,
        ready_item_count=ready_item_count,
        payload_bytes=payload_bytes,
    )
    return payload


def _emit_home_entry_view_payload_profile(
    payload: schemas.HomeEntryViewResponse,
) -> None:
    if not home_entry_view_observability.enabled():
        return
    serialization_started_at = home_entry_view_observability.mark()
    payload_bytes = _json_response_body_size(payload)
    visible_classroom_count = sum(
        1 for classroom in payload.classrooms if classroom.visibility == "visible"
    )
    home_entry_view_observability.emit(
        "home.entry_view.payload_profile",
        duration_ms_value=home_entry_view_observability.duration_ms(
            serialization_started_at
        ),
        fields={
            "payload_bytes": payload_bytes,
            "ongoing_course_count": len(payload.ongoing_courses),
            "celestial_event_count": len(payload.celestial_timeline.events),
            "classroom_count": len(payload.classrooms),
            "visible_classroom_count": visible_classroom_count,
        },
    )


def _json_response_body_size(payload: Any) -> int:
    return len(JSONResponse(content=jsonable_encoder(payload)).body)
