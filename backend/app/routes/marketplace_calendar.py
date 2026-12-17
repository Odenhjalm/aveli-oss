
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse
from psycopg import Error as DatabaseError

from ..auth import AppEntryUser
from ..db import pool
from ..services import marketplace_calendar_service as service
from ..services.teacher_session_service import SessionError

router = APIRouter(tags=["marketplace-calendar"])
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
NOT_LIT_DETAIL = "marketplace_calendar_not_lit"

TEXTS = {
    "calendar.title": "Kalender",
    "kind.paid": "Betald session", "kind.practice": "Gratis praktik",
    "requirement.payment_required": "Betalning krävs. Öppen för alla medlemmar.",
    "requirement.invitation_required": "Endast med inbjudan från en kamrat. Kräver kvalificerande runda.",
    "role.open": "Ledig tid", "role.own_offer": "Din tid", "role.my_booking": "Din bokning", "role.sold": "Såld session",
    "state.open": "Ledig", "state.booked": "Bokad", "state.waiting_payment": "Väntar på betalning", "state.payment_verified": "Betalningen är verifierad",
    "flag.conflicts": "Krockar med en av dina andra tider.",
    "empty": "Inga tider i den här perioden.",
    "error.not_found": "Det du söker kunde inte hittas.",
    "error.request_invalid": "Perioden kunde inte godtas. Välj högst två månader.",
}


@router.get("/marketplace-calendar")
async def marketplace_calendar(
    current: AppEntryUser,
    start: datetime | None = Query(None, alias="from"),
    end: datetime | None = Query(None, alias="to"),
):
    if not service.MARKETPLACE_CALENDAR_LIT:
        raise HTTPException(status_code=410, detail=NOT_LIT_DETAIL)
    now = datetime.now(timezone.utc)
    start = start or now
    end = end or start + timedelta(days=31)
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                data = await service.calendar(conn, current["id"], start=start, end=end)
        return JSONResponse({"data": data, "texts": TEXTS}, headers=HEADERS)
    except SessionError as exc:
        key = "error." + exc.code
        return JSONResponse({"detail": {"code": exc.code, "message": TEXTS.get(key, TEXTS["error.request_invalid"])}},
                            status_code=exc.status_code, headers=HEADERS)
    except DatabaseError:
        return JSONResponse({"detail": {"code": "unavailable"}}, status_code=503, headers=HEADERS)
