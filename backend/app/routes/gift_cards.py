"""Gift card API. Authentication owns checkout, receipts and redemption."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response
from fastapi.responses import JSONResponse

from ..auth import CurrentUser
from ..schemas.gift_cards import (
    GiftAvailability,
    GiftCheckoutRequest,
    GiftCheckoutResponse,
    GiftKind,
    GiftMailRequest,
    GiftOrderResponse,
    GiftRedeemRequest,
    GiftRedeemResponse,
)
from ..services import gift_card_mail, gift_card_service as gifts

router = APIRouter(prefix="/api/gift-cards", tags=["gift-cards"])


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Pragma"] = "no-cache"


def _error(exc: gifts.GiftCardError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=exc.envelope(),
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/campaign")
async def campaign(response: Response):
    _private(response)
    if not gifts.sales_open() or not gifts.advent_offer():
        return {"active": False}
    try:
        gifts._checkout_configured()
        await gifts._require_storage()
    except gifts.GiftCardError:
        return {"active": False}
    return {"active": True}


@router.get("/packages")
async def december_packages(response: Response):
    _private(response)
    try:
        return {"packages": await gifts.december_packages()}
    except gifts.GiftCardError as exc:
        return _error(exc)


@router.get("/availability", response_model=GiftAvailability)
async def availability(
    response: Response,
    kind: GiftKind,
    product_id: Annotated[str, Query(min_length=1, max_length=255)],
):
    _private(response)
    return await gifts.availability(kind, product_id)


@router.post("/checkout", response_model=GiftCheckoutResponse)
async def checkout(
    payload: GiftCheckoutRequest, current: CurrentUser, response: Response
):
    _private(response)
    try:
        return await gifts.create_checkout(current, payload)
    except gifts.GiftCardError as exc:
        return _error(exc)


@router.get("/orders/{order_id}", response_model=GiftOrderResponse)
async def order(order_id: UUID, current: CurrentUser, response: Response):
    _private(response)
    try:
        return await gifts.read_order(str(order_id), str(current["id"]))
    except gifts.GiftCardError as exc:
        return _error(exc)


@router.get("/orders")
async def orders(
    current: CurrentUser,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=50)] = 50,
    before: UUID | None = None,
):
    _private(response)
    try:
        return await gifts.list_orders(str(current["id"]), limit=limit, before=before)
    except gifts.GiftCardError as exc:
        return _error(exc)


@router.post("/redeem", response_model=GiftRedeemResponse)
async def redeem(payload: GiftRedeemRequest, current: CurrentUser, response: Response):
    _private(response)
    try:
        return await gifts.redeem(payload.code, str(current["id"]))
    except gifts.GiftCardError as exc:
        return _error(exc)


@router.post("/orders/{order_id}/cards/{number}/email")
async def email_card(
    order_id: UUID,
    number: int,
    payload: GiftMailRequest,
    current: CurrentUser,
    response: Response,
):
    _private(response)
    if number not in (1, 2, 3):
        return _error(gifts.GiftCardError("not_found", 404))
    try:
        return await gift_card_mail.request_delivery(
            str(order_id), number, str(current["id"]), payload.address
        )
    except gifts.GiftCardError as exc:
        return _error(exc)
