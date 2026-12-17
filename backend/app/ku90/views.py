"""KU90-only API, constructed with a trusted session dependency and private register.
No production mount until O6 evidence and operating controls are in place.
"""

from uuid import UUID
from fastapi import APIRouter, Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from .accounting import downloads
from .trades import read_page
from .quarter_workspace import render_exercise
from pydantic import BaseModel, ConfigDict
from typing import Literal


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid")
    form: Literal["person", "company"]
    values: dict[str, str]


class Verification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pending: UUID
    checks: dict[str, dict[str, str]]
    omitted: dict[str, str]


async def no_connect_binding(_actor):
    return False


def private_app():
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def no_cache(request, next_handler):
        response = await next_handler(request)
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.exception_handler(PermissionError)
    async def denied(request, exc):
        return JSONResponse({"detail": "KU90 access denied"}, 403)

    @app.exception_handler(LookupError)
    async def absent(request, exc):
        return JSONResponse({"detail": "KU90 record unavailable"}, 404)

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(ValueError)
    async def incomplete(request, exc):
        return JSONResponse({"detail": "KU90 evidence incomplete"}, 422)

    return app


def reporter_reads(register_dependency, identity_dependency):
    router = APIRouter()
    store, identity = Depends(register_dependency), Depends(identity_dependency)

    @router.get("/{year}/documents/{ref}")
    def document(year: int, ref: UUID, current=identity, reg=store):
        return Response(
            reg.archived(current["id"], year, ref),
            media_type="application/octet-stream",
            headers={"Content-Disposition": "attachment"},
        )

    @router.get("/{year}/reporter/{subject}")
    def report(year: int, subject: UUID, current=identity, reg=store):
        return reg.read(current["id"], year, subject)

    return router


def application(
    register_dependency, identity_dependency, *, has_connect_binding=no_connect_binding
):
    app = private_app()
    app.include_router(
        reporter_reads(register_dependency, identity_dependency), prefix="/ku90"
    )
    app.include_router(
        downloads(register_dependency, identity_dependency), prefix="/ku90"
    )
    store, identity = Depends(register_dependency), Depends(identity_dependency)

    @app.get("/ku90/{year}/information")
    def information(year: int, current=identity):
        return {
            "information": (
                "Exempelbolag AB ansvarar för uppgifterna. För att fullgöra vår skyldighet att rapportera "
                "personliga tjänster kontrollerar vi identitet, adress, skattehemvist, skattenummer "
                "och tillämpliga företags- och kontouppgifter mot dina underlag. Ersättning och "
                "avgifter hämtas från ekonomins bokningar och verifikationer. Uppgifter lämnas till "
                "Skatteverket och kan utbytas med berörda länder. Rapporteringsbevis för "
                f"{year} sparas normalt till och med 31 december {year+7}. För räkenskapsinformation "
                "kan en senare frist gälla. För tillgång eller rättelse, kontakta support@example.invalid "
                "med din ärendereferens. Skicka inga skatte- eller kontonummer med e-post."
            )
        }

    @app.get("/ku90/{year}/reporter/{subject}/pending")
    def pending(year: int, subject: UUID, current=identity, reg=store):
        return reg.pending(current["id"], year, subject)

    @app.post("/ku90/{year}/reporter/{subject}/verify")
    def verify(
        year: int, subject: UUID, body: Verification, current=identity, reg=store
    ):
        return reg.verify(
            current["id"],
            year,
            subject,
            body.pending,
            body.checks,
            omitted=body.omitted,
        )

    @app.get("/ku90/{year}/seller/{subject}/statements/{ref}")
    def statement(year: int, subject: UUID, ref: UUID, current=identity, reg=store):
        content = reg.archived(
            current["id"], year, ref, own_notice=True, subject=subject
        )
        return Response(
            content,
            media_type="application/octet-stream",
            headers={"Content-Disposition": "attachment"},
        )

    @app.get("/ku90/{year}/seller/{subject}")
    def own(year: int, subject: UUID, current=identity, reg=store):
        return reg.read(current["id"], year, subject, own=True)

    @app.post("/ku90/{year}/seller/{subject}")
    def submit(year: int, subject: UUID, body: Submission, current=identity, reg=store):
        return reg.submit(current["id"], year, subject, body.form, body.values)

    async def connected(current=identity):
        if not await has_connect_binding(current["id"]):
            raise PermissionError()
        return current

    @app.get("/ku90/{year}/connect/me/trades")
    def own_trades(
        year: int,
        after: int = Query(0, ge=0, le=2**63 - 1),
        limit: int = Query(50, ge=1, le=200),
        current=Depends(connected),
        reg=store,
    ):
        return read_page(
            reg, current["id"], year, finance=False, after=after, limit=limit
        )

    @app.get("/ku90/{year}/finance/trades")
    def all_trades(
        year: int,
        after: int = Query(0, ge=0, le=2**63 - 1),
        limit: int = Query(50, ge=1, le=200),
        current=identity,
        reg=store,
    ):
        return read_page(
            reg, current["id"], year, finance=True, after=after, limit=limit
        )

    @app.get("/ku90/{year}/quarters/exercise", response_class=HTMLResponse)
    def exercise(year: int, current=identity, reg=store):
        return render_exercise(year, *reg.quarter_exercise(current["id"], year))

    @app.get("/ku90/{year}/quarters")
    def quarters(year: int, current=identity, reg=store):
        return reg.quarters(current["id"], year)

    @app.post("/ku90/{year}/annual")
    def annual(year: int, current=identity, reg=store):
        ref, xml = reg.export(current["id"], year)
        return Response(
            xml, media_type="application/xml", headers={"X-KU90-Reference": str(ref)}
        )

    return app


def aveli_application(register_dependency):
    from app.auth import get_current_user, require_app_entry

    async def identified(request: Request, current=Depends(get_current_user)):
        return await require_app_entry(current, request)

    from app.db import pool
    from .trades import current_connect_account

    async def linked(actor):
        async with pool.connection() as conn:
            return await current_connect_account(conn, actor)

    return application(register_dependency, identified, has_connect_binding=linked)
