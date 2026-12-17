"""Dark C6 directory and independent CurrentUser privacy withdrawal.

Swedish presentation is owned here, including validation and dark responses. All
GET domain work runs in a native read-only transaction. No route changes a payment,
profile or company capability.
"""

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from psycopg import Error as DatabaseError
from pydantic import BaseModel, ConfigDict, Field

from ..auth import AppEntryUser, CurrentUser
from ..db import pool
from ..services import seller_directory_service as directory
from ..services import seller_listing_choice_service as listing
from ..services import seller_listing_lifecycle as lifecycle
from ..services.teacher_session_service import SessionError

MEMBER_READ_LIT = False
MEMBER_WRITE_LIT = False
PRIVACY_WITHDRAW_LIT = False
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
PRESENTATION = {"bundle_id": "dpp.marketplace.sellers.v1", "locale": "sv-SE"}
TEXTS = {
    "marketplace.list.title": "Säljare",
    "marketplace.list.empty": "Inga lediga sessioner matchar ditt val.",
    "marketplace.list.next": "Nästa sida",
    "marketplace.detail.title": "Tjänster",
    "marketplace.detail.back": "Tillbaka",
    "marketplace.loading": "Hämtar…",
    "marketplace.retry": "Försök igen",
    "marketplace.error.unavailable": "Uppgifterna kunde inte hämtas. Försök igen.",
    "marketplace.filter.title": "Filtrera",
    "marketplace.filter.family": "Ämne",
    "marketplace.filter.price": "Högsta pris (kr)",
    "marketplace.filter.duration": "Längd i minuter",
    "marketplace.filter.from": "Från datum",
    "marketplace.filter.to": "Till datum",
    "marketplace.filter.channel": "Kanal",
    "marketplace.filter.all": "Alla",
    "marketplace.filter.apply": "Visa tider",
    "marketplace.filter.reset": "Rensa filter",
    "marketplace.card.seller": "Visa tjänster",
    "marketplace.card.next": "Nästa lediga tid",
    "marketplace.card.offer": "Se tid och pris",
    "marketplace.action.reserve": "Reservera",
    "marketplace.day.choose": "Välj dag",
    "marketplace.day.previous": "Föregående dag",
    "marketplace.day.next": "Nästa dag",
    "marketplace.day.zone": "Svensk tid",
    "marketplace.card.phone": "Telefon",
    "marketplace.seller.private": "Privatperson",
    "marketplace.seller.trader": "Näringsidkare",
    "marketplace.listing.title": "Synlighet i säljarlistan",
    "marketplace.listing.current": "Du har valt att synas i säljarlistan.",
    "marketplace.listing.hidden": "Du har valt att inte synas i säljarlistan.",
    "marketplace.listing.unset": "Du har inte valt att synas i säljarlistan.",
    "marketplace.listing.obsolete": "Informationen har ändrats. Läs den och välj på nytt.",
    "marketplace.listing.yes": "Ja, visa mig",
    "marketplace.listing.no": "Visa mig inte",
    "marketplace.listing.save": "Spara mitt val",
    "marketplace.listing.saving": "Sparar…",
    "marketplace.listing.saved": "Ditt val har sparats.",
    "marketplace.listing.notice": (
        "Vill du synas i listan över säljare? Andra medlemmar kan då se ditt visningsnamn, "
        "din profilbild, om du säljer som lärare eller Aveli Pro, dina sessioner, ämnen, priser "
        "och nästa lediga tider. För Aveli Pro visas diplomet i sessionens ämne. Du kan när "
        "som helst ta bort dig från listan. Dina tidigare bokningar finns kvar."
    ),
    "marketplace.privacy.menu": "Hantera vad andra ser",
    "marketplace.privacy.delist": "Ta bort mig från säljarlistan",
    "marketplace.privacy.confirm": "Vill du ta bort dig från säljarlistan?",
    "marketplace.privacy.body": "Dina tidigare bokningar finns kvar. Du kan välja att synas igen när du får sälja sessioner.",
    "marketplace.privacy.success": "Din begäran att sluta synas i säljarlistan är sparad.",
    "marketplace.export.action": "Hämta mina listval",
    "marketplace.export.loading": "Hämtar…",
    "marketplace.export.ready": "Dina listval är klara att sparas.",
    "marketplace.export.save": "Spara fil",
    "marketplace.export.failed": "Listvalen kunde inte hämtas. Försök igen.",
    "marketplace.export.save_failed": "Filen kunde inte sparas. Försök igen.",
    "marketplace.error.export_changed": "Uppgifterna har ändrats under hämtningen. Börja om för att hämta dina aktuella listval.",
    "marketplace.error.lifecycle_unavailable": "Säljarlistans integritetsfunktioner är inte tillgängliga just nu. Försök igen.",
    "marketplace.cancel": "Avbryt",
    "marketplace.error.not_lit": "Säljarlistan är inte tillgänglig ännu.",
    "marketplace.error.login_required": "Logga in för att fortsätta.",
    "marketplace.error.membership_required": "Ett aktivt medlemskap behövs för att öppna säljarlistan.",
    "marketplace.error.not_available": "Säljaren eller sessionen är inte tillgänglig.",
    "marketplace.error.conflict": "Ditt val har ändrats. Öppna sidan igen och försök på nytt.",
    "marketplace.error.notice_changed": "Informationen har ändrats. Läs den och välj på nytt.",
    "marketplace.error.invalid": "Kontrollera dina val och försök igen.",
}


def _answer(data):
    return JSONResponse({"data": data, "texts": TEXTS, "presentation": PRESENTATION}, headers=HEADERS)


def _error(code, status):
    message = TEXTS.get("marketplace.error." + code, TEXTS["marketplace.error.unavailable"])
    return JSONResponse({"detail": {"code": code, "message": message}, "texts": TEXTS,
                         "presentation": PRESENTATION}, status_code=status, headers=HEADERS)


class SwedishRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def handler(request):
            try:
                return await original(request)
            except RequestValidationError:
                return _error("invalid", 422)
            except SessionError as exc:
                return _error(exc.code, exc.status_code)
            except HTTPException as exc:
                return _error("login_required" if exc.status_code == 401 else
                              "membership_required" if exc.status_code == 403 else
                              "not_available" if exc.status_code == 404 else "invalid", exc.status_code)
        return handler


router = APIRouter(prefix="/marketplace", tags=["seller-directory"], route_class=SwedishRoute)


class ChoiceWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: UUID
    expected_revision: UUID
    choice: Literal["yes", "no"]
    notice_version: str = Field(min_length=1, max_length=128)


class WithdrawalWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: UUID


async def _run(lit, operation, *, readonly=True):
    if not lit:
        return _error("not_lit", 410)
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                if readonly:
                    await conn.execute("set transaction read only")
                result = await operation(conn)
        return _answer(result)
    except SessionError as exc:
        return _error(exc.code, exc.status_code)
    except DatabaseError:
        return _error("unavailable", 503)


def _query(request, *, options=False):
    allowed = {"family_ref", "max_price_sek", "duration_minutes", "from_date", "to_date", "channel", "cursor"}
    if options:
        allowed.add("day")
    query = request.query_params
    if any(key not in allowed or len(query.getlist(key)) != 1 for key in query):
        listing.refuse("invalid", 422)
    try:
        def civil(key):
            value = query.get(key)
            if value is None:
                return None
            result = date.fromisoformat(value)
            if result.isoformat() != value or result == date.max:
                raise ValueError()
            return result

        def integer(key):
            value = query.get(key)
            if value is None:
                return None
            if not value.isascii() or not value.isdecimal() or len(value) > 8:
                raise ValueError()
            return int(value)

        filters = directory.Filters(
            family_ref=UUID(query["family_ref"]) if "family_ref" in query else None,
            max_price_sek=integer("max_price_sek"), duration_minutes=integer("duration_minutes"),
            from_date=civil("from_date"), to_date=civil("to_date"), channel=query.get("channel", "phone"),
        )
        day = civil("day") if options else None
        if options and day is None:
            raise ValueError()
        return filters, query.get("cursor"), day
    except (ValueError, OverflowError):
        listing.refuse("invalid", 422)


async def _privacy_actions(conn, actor):
    await lifecycle.require_runtime_ready(conn)
    await listing.require_active(conn, actor)
    return {"actions": ["withdraw", "export"]}


@router.get("/texts")
async def texts(current: CurrentUser):
    # Neutral labels only: no membership, listing choice, seller or profile read.
    if not PRIVACY_WITHDRAW_LIT:
        return _answer({"actions": []})
    return await _run(True, lambda conn: _privacy_actions(conn, current["id"]))


@router.get("/me/listing-choice/export")
async def export_choices(request: Request, current: CurrentUser):
    if not PRIVACY_WITHDRAW_LIT:
        return _error("not_lit", 410)
    query = request.query_params
    if any(key != "cursor" or len(query.getlist(key)) != 1 for key in query):
        listing.refuse("invalid", 422)
    return await _run(True, lambda conn: lifecycle.export_own(
        conn, current["id"], cursor=query.get("cursor")))


@router.get("/sellers")
async def sellers(request: Request, current: AppEntryUser):
    if not MEMBER_READ_LIT:
        return _error("not_lit", 410)
    filters, cursor, _ = _query(request)
    return await _run(MEMBER_READ_LIT, lambda conn: directory.directory(conn, current["id"], filters, cursor=cursor))


@router.get("/sellers/{seller_ref}")
async def seller(seller_ref: UUID, request: Request, current: AppEntryUser):
    if not MEMBER_READ_LIT:
        return _error("not_lit", 410)
    filters, cursor, _ = _query(request)
    return await _run(MEMBER_READ_LIT, lambda conn: directory.seller_detail(conn, current["id"], seller_ref, filters, cursor=cursor))


@router.get("/sellers/{seller_ref}/sessions/{session_ref}/options")
async def options(seller_ref: UUID, session_ref: UUID, request: Request, current: AppEntryUser):
    if not MEMBER_READ_LIT:
        return _error("not_lit", 410)
    filters, cursor, day = _query(request, options=True)
    return await _run(MEMBER_READ_LIT, lambda conn: directory.session_options(
        conn, current["id"], seller_ref, session_ref, day, filters, cursor=cursor))


@router.get("/me/listing-choice")
async def get_choice(current: AppEntryUser):
    return await _run(MEMBER_READ_LIT, lambda conn: listing.read_choice(
        conn, current["id"], can_write=MEMBER_WRITE_LIT, can_withdraw=PRIVACY_WITHDRAW_LIT))


@router.put("/me/listing-choice")
async def put_choice(payload: ChoiceWrite, current: AppEntryUser):
    return await _run(MEMBER_WRITE_LIT, lambda conn: listing.save_choice(conn, current["id"], payload), readonly=False)


@router.post("/me/listing-choice/withdrawals")
async def withdraw_choice(payload: WithdrawalWrite, current: CurrentUser):
    return await _run(PRIVACY_WITHDRAW_LIT, lambda conn: listing.withdraw(conn, current["id"], payload), readonly=False)
