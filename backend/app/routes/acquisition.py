from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import JSONResponse

from ..auth import CurrentUser, OptionalCurrentUser
from ..routes.entry_state import build_entry_state
from ..schemas.acquisition import (
    AcquisitionContinuationResponse,
    AcquisitionIntentBindRequest,
    AcquisitionIntentBindResponse,
    AcquisitionIntentCreateRequest,
    AcquisitionIntentCreateResponse,
)
from ..services import acquisition_intent_service


router = APIRouter(prefix="/api/acquisition-intents", tags=["acquisition"])


def _raise_acquisition_error(
    exc: acquisition_intent_service.AcquisitionIntentError,
) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail={"error_code": exc.error_code},
    ) from exc


def _acquisition_error_with_message(
    exc: acquisition_intent_service.AcquisitionIntentError,
) -> JSONResponse | None:
    """Return the standard error envelope with a Swedish message suitable for display."""
    if not exc.message:
        return None
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "status": "error",
            "error_code": exc.error_code,
            "message": exc.message,
        },
    )


@router.post(
    "",
    response_model=AcquisitionIntentCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_acquisition_intent(
    payload: AcquisitionIntentCreateRequest,
    current: OptionalCurrentUser,
) -> AcquisitionIntentCreateResponse:
    try:
        row, token = await acquisition_intent_service.create_intent(
            payload,
            current_user=current,
        )
    except acquisition_intent_service.AcquisitionIntentError as exc:
        canonical = _acquisition_error_with_message(exc)
        if canonical is not None:
            return canonical
        _raise_acquisition_error(exc)
    return AcquisitionIntentCreateResponse(
        acquisition_intent_id=row["id"],
        acquisition_intent_token=token,
        status=str(row["status"]),
        destination_path=str(row["destination_path"]),
        expires_at=row["expires_at"],
    )


@router.post(
    "/{acquisition_intent_id}/bind",
    response_model=AcquisitionIntentBindResponse,
)
async def bind_acquisition_intent(
    acquisition_intent_id: UUID,
    payload: AcquisitionIntentBindRequest,
    current: CurrentUser,
) -> AcquisitionIntentBindResponse:
    try:
        row = await acquisition_intent_service.bind_intent_to_user(
            intent_id=str(acquisition_intent_id),
            intent_token=payload.acquisition_intent_token,
            user=current,
        )
    except acquisition_intent_service.AcquisitionIntentError as exc:
        _raise_acquisition_error(exc)
    return AcquisitionIntentBindResponse(
        acquisition_intent_id=row["id"],
        status=str(row["status"]),
        destination_path=str(row["destination_path"]),
    )


@router.get(
    "/next",
    response_model=AcquisitionContinuationResponse,
)
async def resolve_acquisition_continuation(
    current: CurrentUser,
) -> AcquisitionContinuationResponse:
    entry_state = await build_entry_state(current)
    try:
        (
            destination_path,
            status_value,
            reason_code,
        ) = await acquisition_intent_service.resolve_next_destination(
            user=current,
            can_enter_app=entry_state.can_enter_app,
        )
    except acquisition_intent_service.AcquisitionIntentError as exc:
        _raise_acquisition_error(exc)
    return AcquisitionContinuationResponse(
        destination_path=destination_path,
        status=status_value,
        reason_code=reason_code,
    )
