
from datetime import date, datetime, time
from uuid import UUID
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from fastapi.responses import JSONResponse
from psycopg import Error as DatabaseError
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..auth import AppEntryUser
from ..db import pool
from ..services import teacher_checkout_service as checkout
from ..services import teacher_session_service as service
from ..services import seller_session_scheduling as scheduling
from ..services import terms_facts_service as terms
from ..services import connect_provider_adapter as adapter

router = APIRouter(tags=["teacher-sessions"])
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
NOT_LIT_DETAIL = "teacher_sessions_not_lit"

TEXTS = {
    "state.open": "Ledig", "state.reserved": "Reserverad", "state.booked": "Bokad", "state.withdrawn": "Indragen", "state.past": "Passerad",
    "booking.waiting_payment": "Väntar på betalning",
    "booking.payment_verified": "Betalningen är verifierad",
    "booking.booked": "Bokad",
    "booking.cancelled": "Avbokad",
    "booking.expired": "Reservationen har gått ut",
    "booking.refunded": "Återbetald",
    "booking.payment_processing": "Betalningen är mottagen. Bokningen behandlas.",
    "booking.refund_pending": "Bokningen kunde inte slutföras. Återbetalning pågår.",
    "booking.refund_reconciling": "Bokningen kunde inte slutföras. Aveli kontrollerar återbetalningen.",
    "booking.refund_completed": "Bokningen kunde inte slutföras. Hela beloppet är återbetalt.",
    "page.title": "Bokningar", "tab.open": "Lediga tider", "tab.mine": "Mina bokningar", "tab.offers": "Mina sessioner", "tab.sold": "Sålda sessioner",
    "empty.open": "Det finns inga lediga tider just nu.", "empty.mine": "Du har inga bokningar.", "empty.offers": "Du har inte publicerat några sessioner.",
    "empty.sold": "Inga av dina sessioner har bokats.",
    "action.reserve": "Reservera", "action.pay": "Betala", "action.cancel": "Avboka", "action.withdraw": "Dra in", "action.create": "Publicera session",
    "field.title": "Titel", "field.minutes": "Minuter", "field.price": "Pris (kr)", "field.add_time": "Lägg till tid", "field.times": "Tider",
    "label.waiting_until": "Reservationen gäller till", "label.time_left": "Tid kvar att betala: {left}", "label.refunded": "Återbetalt",
    "error.not_found": "Det du söker kunde inte hittas.",
    "error.seller_debt_overdue": "Den här säljaren tar inte emot nya bokningar just nu.",
    "error.request_invalid": "Uppgifterna kunde inte godtas. Kontrollera dem och försök igen.",
    "error.slots_overlap": "Tiderna överlappar varandra.",
    "error.slot_time_invalid": "Tiderna måste ligga minst en timme fram i tiden och inom ungefär sex veckor.",
    "error.slot_in_use": "Tiden är reserverad eller bokad och kan inte dras in.",
    "error.own_session": "Du kan inte boka din egen session.",
    "error.money_not_open": "Betalningar är inte öppna. Ingenting har reserverats.",
    "error.live_not_commissioned": "Betalningar är inte öppna. Ingenting har reserverats.",
    "error.seller_terms_unavailable": "Betalningar är inte öppna. Ingenting har reserverats.",
    "error.slot_unavailable": "Tiden är inte längre ledig.",
    "error.reservation_expired": "Reservationen har gått ut. Välj tiden igen.",
    "error.provider_unavailable": "Betalningen kunde inte startas just nu. Ingenting har debiterats.",
    "error.checkout_conflict": "Betalningen kunde inte startas. Försök igen.",
    "error.payment_verified": "Betalningen är redan verifierad. Kontakta Aveli för återbetalning.",
    "terms.seller.title": "Villkor för säljare",
    "terms.seller.intro": "Läs villkoren innan du säljer sessioner. De gäller för varje betald session du erbjuder.",
    "terms.seller.status": "Jag säljer som",
    "terms.seller.status.private_person": "Privatperson",
    "terms.seller.status.trader": "Näringsidkare",
    "terms.seller.field.name": "Företagets namn", "terms.seller.field.org_no": "Organisationsnummer eller personnummer",
    "terms.seller.field.address": "Adress", "terms.seller.field.email": "E-postadress", "terms.seller.field.phone": "Telefonnummer",
    "terms.seller.accept": "Jag godtar testvillkor {version} som säljare.",
    "terms.seller.submit": "Godkänn villkoren",
    "terms.seller.accepted": "Du godkände version {version} den {date}.",
    "terms.seller.needed": "Du behöver godkänna villkoren innan dina tider kan bokas.",
    "terms.buyer.title": "Köpvillkor för betalda sessioner",
    "terms.buyer.open": "Läs köpvillkoren",
    "terms.buyer.notice": "Exempelsäljare {seller}. Status {status}. Testvillkor {version}.",
    "terms.buyer.status.private_person": "privatperson", "terms.buyer.status.trader": "näringsidkare",
    "action.pay_terms": "Boka och betala",
    "error.terms_version_stale": "Villkoren har uppdaterats. Läs den nya versionen och försök igen.",
    "error.seller_terms_not_accepted": "Säljaren har inte godkänt villkoren. Ingenting har reserverats.",
    "error.trader_identity_incomplete": "Fyll i alla uppgifter om företaget.",
    "error.trader_identity_not_allowed": "Företagsuppgifter anges bara när du säljer som näringsidkare.",
    "error.seller_status_invalid": "Välj om du säljer som privatperson eller näringsidkare.",
    "error.command_conflict": "Begäran kunde inte godtas. Försök igen.",
    "error.buyer_terms_unavailable": "Betalningar är inte öppna. Ingenting har reserverats.",
    "error.buyer_terms_already_bound": "Köpvillkoren är redan godkända för den här reservationen.",
    "error.buyer_terms_not_accepted": "Godkänn köpvillkoren för att betala.",
    "error.terms_integrity_fault": "Villkoren kan inte visas just nu. Ingenting har ändrats.",
    "error.pro_right_missing": "Du kan lägga ut sessioner i de ämnen du är diplomerad i som Aveli Pro. Ingenting har publicerats.",
    "field.family": "Ämne",
    "action.manage": "Hantera",
    "seller.pro.intro": "Som Aveli Pro kan du lägga ut egna betalda sessioner i de ämnen du är diplomerad i.",
    "seller.none": "Du kan lägga ut egna sessioner när du är lärare eller Aveli Pro i en utbildning.",
}


def _refuse_until_lit():
    if not service.TEACHER_SESSIONS_LIT:
        raise HTTPException(status_code=410, detail=NOT_LIT_DETAIL)


class OfferWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    duration_minutes: int = Field(strict=True)
    price_ore: int = Field(strict=True)
    starts: list[datetime] = Field(min_length=1, max_length=service.MAX_SLOTS)
    category_id: UUID | None = None
    category_name: str | None = Field(default=None, min_length=1, max_length=120)
    family_id: UUID | None = None  # required for an Aveli Pro member, absent for a teacher


class SellerTermsAcceptanceWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version_ref: str = Field(min_length=1, max_length=40)
    document_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    status: str = Field(pattern=r"^(private_person|trader)$")
    identity: dict[str, str] | None = None
    command_id: UUID


class CheckoutWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version_ref: str = Field(min_length=1, max_length=40)
    document_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    command_id: UUID


def _version(v):
    if v is None:
        raise terms.TermsError("buyer_terms_unavailable")
    return {"version_ref": v["version_ref"], "document_sha256": v["document_sha256"], "text": v["text"],
            "valid_from": v["valid_from"].isoformat()}


async def _seller_terms(conn, seller_id):
    version = await terms.current_version(conn, "seller")
    if version is None:
        raise terms.TermsError("seller_terms_unavailable")
    state, acceptance = await terms.seller_terms_term(conn, seller_id, adapter.server_mode())
    return {**_version(version), "accepted": state == "accepted", "trader_fields": list(terms.TRADER_FIELDS),
            "acceptance": None if acceptance is None else {
                "status": acceptance["status_declaration"], "accepted_at": acceptance["accepted_at"].isoformat(),
                "version_ref": acceptance["version_ref"]}}


async def _accept_seller_terms(conn, seller_id, payload):
    await terms.accept_seller_terms(conn, seller_id, mode=adapter.server_mode(), version_ref=payload.version_ref,
                                    document_sha256=payload.document_sha256, status=payload.status,
                                    identity=payload.identity, command_id=payload.command_id)
    return await _seller_terms(conn, seller_id)


async def _buyer_terms(conn):
    return _version(await terms.current_version(conn, "buyer"))


def _answer(data, status_code=200):
    return JSONResponse({"data": data, "texts": TEXTS}, status_code=status_code, headers=HEADERS)


async def _run(operation, status_code=200):
    _refuse_until_lit()
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                return _answer(await operation(conn), status_code)
    except terms.TermsError as exc:
        code = "not_found" if exc.code == "not_found" else exc.code
        status = 404 if code == "not_found" else 503 if code == "terms_integrity_fault" else 409
        return JSONResponse({"detail": {"code": code, "message": TEXTS.get("error." + code, TEXTS["error.request_invalid"])}},
                            status_code=status, headers=HEADERS)
    except service.SessionError as exc:
        key = "error." + exc.code
        detail = {"code": exc.code, "message": TEXTS.get(key, TEXTS["error.request_invalid"])}
        if exc.reason:
            detail["reason"] = exc.reason
        return JSONResponse({"detail": detail}, status_code=exc.status_code, headers=HEADERS)
    except HTTPException as exc:
        return JSONResponse({"detail":{"code":"request_invalid","message":exc.detail}}, status_code=exc.status_code, headers=HEADERS)
    except DatabaseError:
        return JSONResponse({"detail": {"code": "unavailable", "message": TEXTS["error.scheduling_unavailable"]}}, status_code=503, headers=HEADERS)


def _directory_required():
    # C6 owns current visibility and membership. Never fall back to unfiltered discovery.
    return JSONResponse(
        {"detail": {"code": "seller_directory_required",
                    "message": "Välj en lärare eller diplomerad under Bokningar för att se lediga tider."}},
        status_code=410, headers=HEADERS,
    )


@router.get("/teacher-sessions/open")
async def open_slots(current: AppEntryUser):
    return _directory_required()


@router.get("/teacher-sessions/mine")
async def my_offers(current: AppEntryUser):
    return await _run(lambda conn: service.list_mine(conn, current["id"]))


@router.post("/teacher-sessions")
async def create_offer(payload: OfferWrite, current: AppEntryUser):
    return await _run(lambda conn: service.create_offer(
        conn, current["id"], title=payload.title, duration_minutes=payload.duration_minutes,
        price_ore=payload.price_ore, starts=payload.starts, family_id=payload.family_id,
        category_id=payload.category_id, category_name=payload.category_name), 201)


@router.get("/teacher-sessions/seller-families")
async def seller_families(current: AppEntryUser):
    return await _run(lambda conn: service.seller_families(conn, current["id"]))


@router.post("/teacher-sessions/slots/{slot_id}/withdrawals")
async def withdraw(slot_id: UUID, current: AppEntryUser):
    return await _run(lambda conn: service.withdraw_slot(conn, current["id"], slot_id))


@router.post("/teacher-sessions/slots/{slot_id}/reservations")
async def reserve(slot_id: UUID, current: AppEntryUser):
    return await _run(lambda conn: service.reserve(conn, current["id"], slot_id), 201)


@router.post("/teacher-sessions/reservations/{reservation_id}/releases")
async def release(reservation_id: UUID, current: AppEntryUser):
    return await _run(lambda conn: service.release_reservation(conn, current["id"], reservation_id))


@router.post("/teacher-sessions/reservations/{reservation_id}/checkouts")
async def start_checkout(reservation_id: UUID, payload: CheckoutWrite, current: AppEntryUser):
    if not checkout.TEACHER_CHECKOUT_LIT:
        raise HTTPException(status_code=410, detail="teacher_checkout_not_lit")
    buyer_terms = {"version_ref": payload.version_ref, "document_sha256": payload.document_sha256, "command_id": payload.command_id}
    return await _run(lambda conn: checkout.issue(conn, current["id"], reservation_id, buyer_terms=buyer_terms), 201)


@router.get("/teacher-sessions/seller-terms")
async def seller_terms(current: AppEntryUser):
    """S03i: the stored seller terms in force, their hash and the caller's own acceptance state."""
    return await _run(lambda conn: _seller_terms(conn, current["id"]))


@router.post("/teacher-sessions/seller-terms/acceptances")
async def accept_seller_terms(payload: SellerTermsAcceptanceWrite, current: AppEntryUser):
    """S03j: accept the version in force with a status declaration. An acceptance grants no seller right by itself."""
    return await _run(lambda conn: _accept_seller_terms(conn, current["id"], payload), 201)


@router.get("/teacher-sessions/buyer-terms")
async def buyer_terms(current: AppEntryUser):
    """S03y: the stored buyer terms in force, shown before the pay button."""
    return await _run(lambda conn: _buyer_terms(conn))


@router.get("/teacher-bookings/mine")
async def my_bookings(current: AppEntryUser):
    return await _run(lambda conn: service.my_bookings(conn, current["id"]))


@router.get("/teacher-bookings/sold")
async def sold_bookings(current: AppEntryUser):
    return await _run(lambda conn: service.my_bookings(conn, current["id"], as_seller=True))


TEXTS.update({
    "scheduling.create": "Skapa session",
    "scheduling.edit": "Ändra session",
    "scheduling.save": "Spara session",
    "scheduling.saving": "Sparar…",
    "scheduling.cancel": "Avbryt",
    "scheduling.add_length": "Lägg till längd",
    "scheduling.remove_length": "Ta bort längden",
    "scheduling.notice": "Minsta framförhållning i timmar",
    "scheduling.notice_help": "Till exempel 1,5, 2 eller 24 timmar.",
    "scheduling.validation": "Fyll i titel och välj 15–180 minuter i femminuterssteg och 200–20 000 kr för varje längd.",
    "scheduling.duplicate_length": "Ange varje längd en gång.",
    "scheduling.validation_notice": "Ange minst 1 och under 1 000 timmar, i hela minuter.",
    "scheduling.family_required": "Välj ett ämne som du får sälja sessioner inom.",
    "scheduling.failed": "Sessionen kunde inte sparas. Försök igen.",
    "scheduling.account_changed": "Öppna Mina sessioner igen.",
    "scheduling.add_availability": "Lägg till lediga tider",
    "scheduling.edit_availability": "Ändra lediga tider",
    "scheduling.withdraw_availability": "Dra in tiden",
    "scheduling.add_break": "Lägg in paus",
    "scheduling.edit_break": "Ändra paus",
    "scheduling.withdraw_break": "Ta bort paus",
    "scheduling.remove": "Ta bort session",
    "scheduling.remove_confirm": "Ta bort sessionen?",
    "scheduling.remove_info": "Lediga tider försvinner. Redan bokade sessioner behåller sin tid och sitt pris.",
    "scheduling.keep": "Behåll sessionen",
    "scheduling.done": "Ändringarna är sparade.",
    "scheduling.command_failed": "Åtgärden kunde inte slutföras. Försök igen.",
    "scheduling.notice_summary": "Minsta framförhållning: {minutes} minuter.",
    "scheduling.pause": "Paus",
    "scheduling.break_scope": "Paus för dina betalda sessioner",
    "scheduling.retry": "Försök igen",
    "scheduling.empty": "Skapa en session och lägg till dina lediga tider.",
    "scheduling.swedish_time": "Svensk tid",
    "scheduling.choose_day": "Välj dag",
    "scheduling.previous_day": "Föregående dag",
    "scheduling.next_day": "Nästa dag",
    "scheduling.days_scope": "Visar lediga tider för vald dag.",
    "scheduling.legacy_times": "Tidigare publicerade tider",
    "error.offer_changed": "Sessionen har ändrats. Öppna den igen innan du sparar.",
    "error.offer_basis_immutable": "Ämnet och kategorin hör till den här sessionen. Skapa en ny session om du vill ändra dem.",
    "error.availability_invalid": "Sluttiden måste vara senare än starttiden samma dag.",
    "error.availability_no_start": "Ingen vald starttid rymmer sessionen med den här framförhållningen.",
    "error.availability_overlap": "Intervallet överlappar en befintlig tillgänglighet för sessionen.",
    "error.availability_changed": "Tillgängligheten har ändrats. Öppna den igen innan du sparar.",
    "error.preview_one_day": "Välj en dag att förhandsvisa.",
    "error.duplicate_duration": "Ange varje längd en gång.",
    "error.break_changed": "Pausen har ändrats. Öppna den igen innan du sparar.",
    "error.break_overlap": "Pausen överlappar en annan paus.",
    "error.break_reserved": "Det finns redan en reservation eller bokning under pausen.",
    "error.scheduling_unavailable": "Bokningsuppgifterna kunde inte hämtas eller sparas. Försök igen.",
})


class _SchedulingRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def private(request: Request):
            try:
                return await handle(request)
            except RequestValidationError:
                # Never echo payload values or Pydantic's English diagnostics to a member.
                return JSONResponse(
                    {"detail": {"code": "request_invalid", "message": TEXTS["error.request_invalid"]}},
                    status_code=422, headers=HEADERS,
                )

        return private


scheduling_router = APIRouter(prefix="/teacher-sessions/scheduling", route_class=_SchedulingRoute)


class SchedulingCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)
    request_id: UUID


class SchedulingExpectedCommand(SchedulingCommand):
    expected_revision_id: UUID


class SchedulingDurationPrice(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    duration_minutes: int = Field(strict=True, ge=15, le=180, multiple_of=5)
    price_ore: int = Field(strict=True, ge=20000, le=2000000, multiple_of=100)


class SchedulingOffer(SchedulingCommand):
    title: str = Field(min_length=1, max_length=120)
    family_id: UUID | None = None
    category_id: UUID | None = None
    category_name: str | None = Field(default=None, min_length=1, max_length=120)
    notice_minutes: int = Field(default=60, strict=True, ge=60, lt=60000)
    variants: list[SchedulingDurationPrice] = Field(min_length=1, max_length=34)
    expected_revision_id: UUID | None = None

    @model_validator(mode="after")
    def unique_durations(self):
        if len({option.duration_minutes for option in self.variants}) != len(self.variants):
            raise ValueError("duplicate_duration")
        return self


class SchedulingAvailability(SchedulingCommand):
    dates: list[date] = Field(min_length=1, max_length=45)
    from_time: time
    until_time: time

    @field_validator("dates")
    @classmethod
    def unique_dates(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("duplicate_date")
        return sorted(value)

    @field_validator("from_time", "until_time")
    @classmethod
    def civil_minute(cls, value):
        if value.tzinfo is not None or value.second or value.microsecond:
            raise ValueError("local_minute_required")
        return value


class SchedulingOfferAvailability(SchedulingAvailability):
    expected_revision_id: UUID
    start_minutes: list[Annotated[int, Field(strict=True, ge=0, lt=1440)]] = Field(default_factory=list, max_length=1440)
    replaces_window_id: UUID | None = None

    @field_validator("start_minutes")
    @classmethod
    def unique_starts(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("duplicate_start")
        return sorted(value)


class SchedulingReservation(SchedulingCommand):
    revision_id: UUID
    window_id: UUID
    starts_at: datetime

    @field_validator("starts_at")
    @classmethod
    def exact_instant(cls, value):
        if value.tzinfo is None or value.second or value.microsecond:
            raise ValueError("aware_minute_required")
        return value


@scheduling_router.get("")
async def seller_schedule(current: AppEntryUser):
    return await _run(lambda conn: scheduling.projection(conn, current["id"]))


@scheduling_router.get("/open")
async def seller_schedule_open(current: AppEntryUser):
    return _directory_required()


@scheduling_router.post("/offers")
async def seller_schedule_create(payload: SchedulingOffer, current: AppEntryUser):
    return await _run(lambda conn: scheduling.create_offer(conn, current["id"], payload), 201)


@scheduling_router.post("/offers/{offer_id}/edit")
async def seller_schedule_edit(offer_id: UUID, payload: SchedulingOffer, current: AppEntryUser):
    return await _run(lambda conn: scheduling.edit_offer(conn, current["id"], offer_id, payload))


@scheduling_router.post("/offers/{offer_id}/remove")
async def seller_schedule_remove(offer_id: UUID, payload: SchedulingExpectedCommand, current: AppEntryUser):
    return await _run(lambda conn: scheduling.remove_offer(conn, current["id"], offer_id, payload))


@scheduling_router.post("/offers/{offer_id}/availability/preview")
async def seller_schedule_preview(offer_id: UUID, payload: SchedulingOfferAvailability, current: AppEntryUser):
    return await _run(lambda conn: scheduling.preview(conn, current["id"], offer_id, payload))


@scheduling_router.post("/offers/{offer_id}/availability")
async def seller_schedule_availability(offer_id: UUID, payload: SchedulingOfferAvailability, current: AppEntryUser):
    return await _run(lambda conn: scheduling.add_availability(conn, current["id"], offer_id, payload))


@scheduling_router.post("/availability/{window_id}/withdraw")
async def seller_schedule_withdraw_window(window_id: UUID, payload: SchedulingCommand, current: AppEntryUser):
    return await _run(lambda conn: scheduling.withdraw_availability(conn, current["id"], window_id, payload))


@scheduling_router.post("/breaks")
async def seller_schedule_breaks(payload: SchedulingAvailability, current: AppEntryUser):
    return await _run(lambda conn: scheduling.add_breaks(conn, current["id"], payload))


@scheduling_router.post("/breaks/{break_id}/edit")
async def seller_schedule_edit_break(break_id: UUID, payload: SchedulingAvailability, current: AppEntryUser):
    return await _run(lambda conn: scheduling.add_breaks(conn, current["id"], payload, break_id))


@scheduling_router.post("/breaks/{break_id}/withdraw")
async def seller_schedule_withdraw_break(break_id: UUID, payload: SchedulingCommand, current: AppEntryUser):
    return await _run(lambda conn: scheduling.withdraw_break(conn, current["id"], break_id, payload))


@scheduling_router.post("/reservations")
async def seller_schedule_reserve(payload: SchedulingReservation, current: AppEntryUser):
    return await _run(lambda conn: scheduling.reserve(conn, current["id"], payload), 201)


router.include_router(scheduling_router)
