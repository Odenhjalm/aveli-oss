from __future__ import annotations

from json import JSONDecodeError
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from ..auth import CurrentUser
from ..schemas import CheckoutCreateResponse, MarketingConversionSignal
from ..services import checkout_service, meta_capi_service

from ..services.purchase_receipt import PurchaseReceipt, read_receipt

router = APIRouter(prefix="/api/checkout", tags=["checkout"])


@router.post(
    "/create",
    response_model=CheckoutCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_checkout_handler(
    request: Request,
    current: CurrentUser,
) -> CheckoutCreateResponse | JSONResponse:
    try:
        payload = await request.json()
    except JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kursbetalning kräver JSON-innehåll i begäran",
        ) from exc

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kursbetalning kräver ett objekt i begäran",
        )

    allowed_keys = {"slug", "marketing_signal"}
    extra_keys = sorted(str(key) for key in payload.keys() if key not in allowed_keys)
    if extra_keys:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kursbetalning accepterar bara fälten slug och marketing_signal",
        )

    slug = payload.get("slug")
    if not isinstance(slug, str) or not slug.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kursbetalning kräver en ifylld slug",
        )

    # MPI-F: optional, only present after marketing consent. A malformed
    # signal is a 400 like any other bad field; a missing one is silence.
    signal_payload = payload.get("marketing_signal")
    if signal_payload is not None:
        try:
            MarketingConversionSignal.model_validate(signal_payload)
        except ValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Kursbetalning fick ett ogiltigt marketing_signal",
            ) from exc

    try:
        launch = await checkout_service.create_course_checkout(current, slug.strip())
    except checkout_service.CourseCheckoutRefusal as exc:
        # A refusal the buyer reads ("the payment is being processed", "Stripe
        # could not be asked"): the canonical envelope, which the app shows.
        return JSONResponse(status_code=exc.status_code, content=exc.envelope())
    if launch.order_id:
        if signal_payload is not None:
            # The account's consent ledger can still refuse it (a withdrawal
            # made on another device); the service checks and clears.
            await meta_capi_service.attach_signal_to_order(
                order_id=str(launch.order_id),
                user_id=str(current.get("id") or ""),
                signal=meta_capi_service.capture_signal(signal_payload, request),
            )
        else:
            await meta_capi_service.clear_signal_on_order(str(launch.order_id))
    return launch

@router.get("/result", response_model=PurchaseReceipt)
async def purchase_receipt(
    current: CurrentUser,
    order_id: UUID | None = None,
    session_id: str | None = Query(default=None, min_length=1, max_length=255),
) -> PurchaseReceipt:
    receipt = await read_receipt(user_id=current["id"], order_id=order_id, session_id=session_id)
    if receipt is None:
        raise HTTPException(status_code=404, detail="Köpet kunde inte hittas.")
    return receipt
