"""C3-S02w/x. Grant and projection share one fresh read-only transaction."""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from psycopg import Error as DatabaseError
from psycopg.pq import TransactionStatus

from ..db import pool
from ..permissions import AdminEntryUser
from ..services import text_catalog_service as texts
from ..services.practice_booking_service import PracticeError, t
from ..services.practice_quality_service import QualityService
from .practice_bookings import query
from .practice_reports import HEADERS, body

router = APIRouter(tags=["practice"])


def rejection(exc):
    key = "bootstrap.operator.load_failed" if exc.code == "practice_processing_unavailable" else (
        "error." + exc.code.removeprefix("practice_")
    )
    return JSONResponse({"detail": {"code": exc.code, "facts": {}, "message": t(key)}},
                        status_code=exc.status_code, headers=HEADERS)


async def read(request, current, quality_ref=None):
    actor = current["id"]
    try:
        async with pool.connection() as conn:
            if conn.info.transaction_status != TransactionStatus.IDLE:
                raise PracticeError("processing_unavailable")
            async with conn.transaction():
                await conn.execute("set transaction isolation level repeatable read read only")
                service = QualityService(conn)
                await service.admit(actor)
                params = query(request, ("cursor",) if quality_ref is None else ())
                await body(request)
                if quality_ref is None:
                    data = await service.listing(actor, params.get("cursor"))
                else:
                    data = await service.detail(quality_ref)
        return JSONResponse({"data": data.model_dump(mode="json"),
                             "text_bundles": [texts.get_bundle("practice.operator.v1", "sv-SE")]}, headers=HEADERS)
    except PracticeError as exc:
        return rejection(exc)
    except DatabaseError:
        return rejection(PracticeError("processing_unavailable"))


@router.get("/operator/practice/quality")
async def quality_list(request: Request, current: AdminEntryUser):
    return await read(request, current)


@router.get("/operator/practice/quality/{quality_ref}")
async def quality_detail(quality_ref: str, request: Request, current: AdminEntryUser):
    return await read(request, current, quality_ref)
