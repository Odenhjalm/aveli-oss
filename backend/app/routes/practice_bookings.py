
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from pydantic import ValidationError
from psycopg import Error as DatabaseError, errors
from ..auth import AppEntryUser
from ..db import pool
from ..schemas.practice_bookings import (
    CommandWrite,
    ContactWrite,
    LinkWrite,
    SlotWrite,
    BookingAccept,
)
from ..services.practice_booking_service import (
    PracticeService,
    PracticeError,
    WorkspaceRecovery,
    uid,
    t,
)
from ..services import practice_booking_terms as terms, text_catalog_service as texts

router = APIRouter(tags=["practice"])


def error_response(exc):
    if isinstance(exc, WorkspaceRecovery):
        return JSONResponse(
            jsonable_encoder({"detail": exc.detail}),
            status_code=409,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )
    return JSONResponse(
        {
            "detail": {
                "code": exc.code,
                "facts": {},
                "message": terms.ERROR_MESSAGES.get(exc.code)
                or t("error." + exc.code.removeprefix("practice_")),
            }
        },
        status_code=exc.status_code,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


def envelope(data, *, status=200, recipient=False):
    recipient = (
        recipient
        or data.get("viewer") == "recipient"
        or any(x.get("viewer") == "recipient" for x in data.get("items", []))
    )
    return JSONResponse(
        jsonable_encoder(
            {
                "data": data,
                "text_bundles": texts.practice_text_bundles(recipient=recipient),
            }
        ),
        status_code=status,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


async def bounded_body(request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 16384:
            raise PracticeError("request_invalid")
        body.extend(chunk)
    return bytes(body)


async def parse(request, model):
    try:
        # Parsing after AppEntry and registry authorization avoids framework
        # errors containing personal body values before the privacy composer.
        raw = await bounded_body(request)
        return model.model_validate_json(raw)
    except ValidationError as exc:
        if model is SlotWrite and any(
            e["loc"] and e["loc"][0] in ("starts_at", "duration_minutes")
            for e in exc.errors(include_input=False)
        ):
            raise PracticeError("time_invalid") from None
        raise PracticeError("request_invalid") from None


def query(request, allowed=()):
    values = {}
    for key, value in request.query_params.multi_items():
        if key not in allowed or key in values or not value:
            raise PracticeError("request_invalid")
        values[key] = value
    if "rebooks_booking_ref" in values:
        try:
            values["rebooks_booking_ref"] = uid(values["rebooks_booking_ref"])
        except PracticeError:
            raise PracticeError("request_invalid") from None
    return values


async def perform(
    request,
    current,
    operation,
    *,
    model=None,
    family=None,
    round_ref=None,
    ref=None,
    token=None,
    allowed=(),
):
    try:
        values = query(request, allowed)
        family = uid(family) if family is not None else None
        round_ref = uid(round_ref) if round_ref is not None else None
        ref = uid(ref) if ref is not None else None
        payload = await parse(request, model) if model else None
        if not model and await bounded_body(request):
            raise PracticeError("request_invalid")
        actor = str(current["id"])
        recipient_bundle = False
        async with pool.connection() as conn:
            async with conn.transaction():
                svc = PracticeService(conn)
                if model:
                    actual = operation
                    if operation == "link_write":
                        actual = (
                            "link_issue"
                            if payload.mode == "issue_new"
                            else "link_rotate"
                        )
                    data, replay = await svc.mutate(
                        actor,
                        actual,
                        payload,
                        family=family,
                        round_ref=round_ref,
                        ref=ref,
                        token=token,
                    )
                else:
                    await svc.active(actor)
                    if operation == "workspace":
                        data = await svc.workspace(actor, family, round_ref)
                    elif operation == "contact":
                        data = await svc.contact_read(actor)
                    elif operation == "link":
                        data = await svc.link_read(actor, family, round_ref)
                    elif operation == "slots":
                        data = await svc.slot_list(
                            actor, family, round_ref, values.get("cursor")
                        )
                    elif operation == "invitation":
                        data = await svc.invitation(
                            actor,
                            token,
                            values.get("cursor"),
                            values.get("rebooks_booking_ref"),
                        )
                    elif operation == "booking":
                        data = await svc.booking_read(actor, ref)
                    elif operation == "bookings":
                        data = await svc.booking_list(actor, values.get("cursor"))
                    elif operation == "command":
                        data = await svc.command_read(actor, ref)
                        recipient_bundle = await svc.command_recipient_bundle(
                            actor, ref
                        )
                    else:
                        raise PracticeError("not_found")
                    replay = True
        created = (
            model
            and operation in ("link_write", "slot_create", "booking_accept")
            and not replay
        )
        return envelope(
            data, status=201 if created else 200, recipient=recipient_bundle
        )
    except PracticeError as exc:
        return error_response(exc)
    except errors.ExclusionViolation:
        return error_response(PracticeError("overlap"))
    except errors.UniqueViolation:
        return error_response(PracticeError("slot_unavailable"))
    except DatabaseError:
        # SQLSTATE/trigger diagnostics may contain private tuple values; none
        # crosses this boundary, including logs or exception chaining.
        return error_response(PracticeError("processing_unavailable"))


@router.get("/practice/families/{family_id}/rounds/{round_ref}")
async def workspace(
    family_id: str, round_ref: str, request: Request, current: AppEntryUser
):
    return await perform(
        request, current, "workspace", family=family_id, round_ref=round_ref
    )


@router.get("/practice/profile/contact")
async def contact(request: Request, current: AppEntryUser):
    return await perform(request, current, "contact")


@router.put("/practice/profile/contact")
async def save_contact(request: Request, current: AppEntryUser):
    return await perform(request, current, "contact_write", model=ContactWrite)


@router.get("/practice/families/{family_id}/rounds/{round_ref}/links/current")
async def current_link(
    family_id: str, round_ref: str, request: Request, current: AppEntryUser
):
    return await perform(
        request, current, "link", family=family_id, round_ref=round_ref
    )


@router.post("/practice/families/{family_id}/rounds/{round_ref}/links")
async def create_link(
    family_id: str, round_ref: str, request: Request, current: AppEntryUser
):
    return await perform(
        request,
        current,
        "link_write",
        family=family_id,
        round_ref=round_ref,
        model=LinkWrite,
    )


@router.post("/practice/links/{link_ref}/revoke")
async def revoke_link(link_ref: str, request: Request, current: AppEntryUser):
    return await perform(
        request, current, "link_revoke", ref=link_ref, model=CommandWrite
    )


@router.get("/practice/invitations/{token}")
async def invitation(token: str, request: Request, current: AppEntryUser):
    return await perform(
        request,
        current,
        "invitation",
        token=token,
        allowed=("cursor", "rebooks_booking_ref"),
    )


@router.get("/practice/families/{family_id}/rounds/{round_ref}/slots")
async def slots(
    family_id: str, round_ref: str, request: Request, current: AppEntryUser
):
    return await perform(
        request,
        current,
        "slots",
        family=family_id,
        round_ref=round_ref,
        allowed=("cursor",),
    )


@router.post("/practice/families/{family_id}/rounds/{round_ref}/slots")
async def create_slot(
    family_id: str, round_ref: str, request: Request, current: AppEntryUser
):
    return await perform(
        request,
        current,
        "slot_create",
        family=family_id,
        round_ref=round_ref,
        model=SlotWrite,
    )


@router.post("/practice/slots/{slot_ref}/withdraw")
async def withdraw_slot(slot_ref: str, request: Request, current: AppEntryUser):
    return await perform(
        request, current, "slot_withdraw", ref=slot_ref, model=CommandWrite
    )


@router.post("/practice/invitations/{token}/bookings")
async def accept_booking(token: str, request: Request, current: AppEntryUser):
    return await perform(
        request, current, "booking_accept", token=token, model=BookingAccept
    )


@router.get("/practice/bookings/{booking_ref}")
async def booking(booking_ref: str, request: Request, current: AppEntryUser):
    return await perform(request, current, "booking", ref=booking_ref)


@router.get("/practice/bookings")
async def bookings(request: Request, current: AppEntryUser):
    return await perform(request, current, "bookings", allowed=("cursor",))


@router.post("/practice/bookings/{booking_ref}/cancel")
async def cancel_booking(booking_ref: str, request: Request, current: AppEntryUser):
    return await perform(
        request, current, "booking_cancel", ref=booking_ref, model=CommandWrite
    )


@router.get("/practice/commands/{command_id}")
async def command(command_id: str, request: Request, current: AppEntryUser):
    return await perform(request, current, "command", ref=command_id)


@router.get("/practice/presentation-texts")
async def presentation_texts(request: Request):
    try:
        query(request)
        if await bounded_body(request):
            raise PracticeError("request_invalid")
        return JSONResponse(
            texts.practice_bootstrap_bundle(),
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )
    except PracticeError as exc:
        return error_response(exc)
