"""Authenticated calendar for the company's own one-to-one sessions."""

import logging
from datetime import date, datetime, time
from uuid import UUID
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from psycopg import Error as DatabaseError, errors
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictStr

from ..schemas.practice_bookings import normalize_telephone
from ..schemas.company_sessions import OptionalPreparationAnswer
from ..auth import CurrentUser
from ..config import settings
from ..db import pool
from ..services import company_session_checkout as money
from ..services import company_session_service as service
from ..services import company_session_availability as availability
from ..services import company_session_variants as variants

HEADERS = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"}


class BookingRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def private(request: Request):
            try:
                return await handle(request)
            except DatabaseError as error:
                # A PostgreSQL DETAIL can contain the failed row. Keep only the error class.
                logging.getLogger(__name__).error(
                    "company_session_database_error class=%s", type(error).__name__
                )
                return JSONResponse(
                    {
                        "detail": "Bokningsuppgifterna kunde inte hämtas eller sparas. Försök igen."
                    },
                    status_code=503,
                    headers=HEADERS,
                )

        return private


router = APIRouter(
    prefix="/api/company-sessions", tags=["company-sessions"], route_class=BookingRoute
)


class Input(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True
    )


Telephone = Annotated[
    StrictStr, Field(max_length=60), AfterValidator(normalize_telephone)
]


class DurationPrice(Input):
    duration_minutes: int = Field(strict=True, ge=15, le=180, multiple_of=5)
    price_ore: int = Field(strict=True, ge=20000, le=2000000, multiple_of=100)


class Offer(Input):
    category_id: UUID | None = None
    category_name: str | None = Field(default=None, min_length=1, max_length=120)
    request_id: UUID
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=2000)
    delivery_method: str = Field(default=service.PHONE, min_length=1, max_length=300)
    preparation_question: str | None = Field(default=None, min_length=1, max_length=280)
    duration_minutes: int = Field(strict=True, ge=15, le=180)
    price_ore: int = Field(strict=True, ge=20000, le=2000000)
    company_notice_minutes: int = Field(default=60, strict=True, ge=60, lt=60000)
    additional_variants: list[DurationPrice] = Field(
        default_factory=list, max_length=33
    )
    starts: list[datetime] = Field(default_factory=list, max_length=20)


class Availability(Input):
    request_id: UUID
    dates: list[date] = Field(min_length=1, max_length=45)
    from_time: time
    until_time: time


class OfferAvailability(Availability):
    start_minutes: list[Annotated[int, Field(strict=True, ge=0, lt=1440)]] | None = (
        Field(default=None, max_length=1440)
    )
    replaces_window_id: UUID | None = None


class AvailabilityPass(Availability):
    revision_ids: list[UUID] = Field(min_length=1, max_length=250)
    start_minutes: list[Annotated[int, Field(strict=True, ge=0, lt=1440)]] = Field(
        max_length=1440
    )
    previous_windows: list[UUID] = Field(default_factory=list, max_length=250)


class PassWindows(Input):
    window_ids: list[UUID] = Field(min_length=1, max_length=250)


class Checkout(Input):
    telephone: Telephone | None = Field(
        default=None, repr=False
    )  # An existing reservation can be resumed without resubmission.
    request_id: UUID
    slot_id: UUID | None = None
    window_id: UUID | None = None
    starts_at: datetime | None = None
    revision_id: UUID
    price_ore: int = Field(strict=True, gt=0)
    terms_version: str
    terms_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    early_start: bool = Field(strict=True)
    booking_sms: bool | None = Field(default=None, strict=True)
    preparation_answer: OptionalPreparationAnswer = Field(default=None, repr=False)


def answer(result):
    return JSONResponse(jsonable_encoder(result), headers=HEADERS)


async def run(operation, *args):
    async with pool.connection() as conn, conn.transaction():
        return answer(await operation(conn, *args))


@router.get("")
async def calendar(user: CurrentUser):
    return await run(service.calendar, user["id"])


@router.post("/offers")
async def create(data: Offer, user: CurrentUser):
    return await run(variants.create, user["id"], data)


@router.post("/offers/{revision_id}/edit")
async def edit_offer(revision_id: UUID, data: Offer, user: CurrentUser):
    return await run(variants.edit, user["id"], revision_id, data)


@router.post("/offers/{revision_id}/remove")
async def remove_offer(revision_id: UUID, user: CurrentUser):
    return await run(variants.remove, user["id"], revision_id)


@router.post("/breaks")
async def add_breaks(data: Availability, user: CurrentUser):
    return await run(availability.add_breaks, user["id"], data)


@router.post("/breaks/{break_id}/edit")
async def edit_break(break_id: UUID, data: Availability, user: CurrentUser):
    return await run(availability.add_breaks, user["id"], data, break_id)


@router.post("/breaks/{break_id}/withdraw")
async def remove_break(break_id: UUID, user: CurrentUser):
    return await run(availability.remove_break, user["id"], break_id)


@router.post("/passes")
async def save_pass(data: AvailabilityPass, user: CurrentUser):
    return await run(availability.save_pass, user["id"], data)


@router.post("/passes/preview")
async def preview_pass(data: AvailabilityPass, user: CurrentUser):
    return await run(availability.preview_pass, user["id"], data)


@router.post("/passes/withdraw")
async def withdraw_pass(data: PassWindows, user: CurrentUser):
    return await run(availability.withdraw_pass, user["id"], data.window_ids)


@router.post("/offers/{revision_id}/availability/preview")
async def preview_availability(
    revision_id: UUID, data: OfferAvailability, user: CurrentUser
):
    return await run(availability.preview, user["id"], revision_id, data)


@router.post("/offers/{revision_id}/availability")
async def add_availability(
    revision_id: UUID, data: OfferAvailability, user: CurrentUser
):
    return await run(availability.add, user["id"], revision_id, data)


@router.post("/availability/{window_id}/withdraw")
async def withdraw_availability(window_id: UUID, user: CurrentUser):
    return await run(availability.withdraw, user["id"], window_id)


@router.post("/offers/{revision_id}/publish")
async def publish(revision_id: UUID, user: CurrentUser):
    from ..services import company_session_catalog

    return answer(await company_session_catalog.publish(user["id"], revision_id))


@router.post("/slots/{slot_id}/withdraw")
async def withdraw_slot(slot_id: UUID, user: CurrentUser):
    return await run(service.withdraw_slot, user["id"], slot_id)


@router.post("/checkout")
async def checkout(data: Checkout, user: CurrentUser, request: Request):
    origin = urlsplit(str(settings.frontend_base_url or ""))
    if request.headers.get("origin") != f"{origin.scheme}://{origin.netloc}":
        service.refuse("Öppna Avelis webbplats för att betala.", 403)
    if origin.scheme != "https":
        try:
            environment = money.stripe_mode.resolve_stripe_context().mode.value
        except money.stripe_mode.StripeConfigurationError:
            environment = None
        if not money.local_test_return(origin, environment):
            service.refuse("Öppna Avelis webbplats för att betala.", 403)
    if origin.username or origin.password or not origin.hostname:
        service.refuse("Öppna Avelis webbplats för att betala.", 403)
    try:
        return answer(await money.checkout(user, data))
    except (errors.ExclusionViolation, errors.UniqueViolation):
        service.refuse("Tiden kan inte reserveras. Uppdatera kalendern.")


@router.get("/orders/{order_id}/performer-details")
async def performer_details(order_id: UUID, user: CurrentUser):
    from ..services.company_session_performer_view import read

    return await run(read, user["id"], order_id)


class PreparationAnswer(Input):
    answer: StrictStr = Field(max_length=1000, repr=False)


@router.get("/orders/{order_id}/preparation")
async def read_preparation(order_id: UUID, user: CurrentUser):
    from ..services.company_session_contact import preparation

    return await run(preparation, user["id"], order_id)


@router.post("/orders/{order_id}/preparation")
async def save_preparation(order_id: UUID, data: PreparationAnswer, user: CurrentUser):
    from ..services.company_session_contact import preparation

    return await run(preparation, user["id"], order_id, data.answer)


class ContactCorrection(Input):
    telephone: Telephone = Field(repr=False)


@router.get("/orders/{order_id}/contact")
async def read_contact(order_id: UUID, user: CurrentUser):
    from ..services.company_session_contact import access

    return await run(access, user["id"], order_id)


@router.post("/orders/{order_id}/contact")
async def correct_contact(order_id: UUID, data: ContactCorrection, user: CurrentUser):
    from ..services.company_session_contact import access

    return await run(access, user["id"], order_id, data.telephone)


class ContractAction(Input):
    withdrawal_name: str | None = Field(default=None, min_length=1, max_length=160)
    receipt_email: str | None = Field(default=None, max_length=320)
    confirm_withdrawal: Literal[True] | None = None
    request_id: UUID
    action: Literal[
        "release",
        "cancel",
        "withdraw",
        "complaint_request",
        "performer_cancel",
        "performed",
        "payment_error",
        "complaint",
    ]
    minutes: int | None = Field(default=None, ge=1, le=180, strict=True)
    amount_ore: int | None = Field(default=None, ge=1, le=2000000, strict=True)


@router.post("/orders/{order_id}/actions")
async def contract_action(order_id: UUID, data: ContractAction, user: CurrentUser):
    from ..services import company_session_rights as rights

    if data.action == "release":
        return answer(await money.release(user["id"], order_id))
    return await run(rights.request, user["id"], order_id, data)
