
import json
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from psycopg import Error as DatabaseError

from ..auth import AppEntryUser
from ..permissions import AdminEntryUser
from ..db import pool
from ..schemas.pro import (
    ProAnswerWrite,
    ProApplicationSubmit,
    ProPresentationWrite,
    ProReinstatementDecisionWrite,
    ProReviewDecisionWrite,
    ProSuspensionWrite,
)
from ..repositories import pro as pro_repo
from ..services.pro_service import ProService, ProError, t, uid
from ..services import text_catalog_service as texts

router = APIRouter(tags=["pro"])
operator_router = APIRouter(prefix="/operator", tags=["pro-operator"])
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
MEMBER_GROUPS_LIT = False
REVIEW_GROUPS_LIT = False
NOT_LIT_DETAIL = "pro_surface_not_lit"
# Contexts of the earlier order. They answer 410, which every client hides.
RETIRED_CONTEXTS = ("requirements_view", "final_exam_result")


def _refuse_until_lit(lit):
    if not lit:
        raise HTTPException(status_code=410, detail=NOT_LIT_DETAIL)


def member_lit():
    return MEMBER_GROUPS_LIT and not texts.pro_lighting_blockers()


def writable():
    from ..config import settings

    return settings.capability_policy_runtime_posture != "ios_external_beta_readonly"


def error_response(exc):
    text_id = "pro.error." + exc.code.removeprefix("pro_")
    if exc.code == "pro_teacher_excluded" and getattr(exc, "operator", False):
        text_id = "pro.operator.error.teacher_excluded"
    return JSONResponse(
        {"detail": {"code": exc.code, "facts": {}, "message": t(text_id)}},
        status_code=exc.status_code,
        headers=HEADERS,
    )


def envelope(data, *, status=200, operator=False):
    bundles = texts.pro_text_bundles(operator=operator)
    if _carries_account(data):
        bundles = bundles + texts.connect_text_bundles()
    return JSONResponse(
        jsonable_encoder({"data": data, "text_bundles": bundles}),
        status_code=status,
        headers=HEADERS,
    )


def _carries_account(data):
    if not isinstance(data, dict):
        return False
    if data.get("account") is not None:
        return True
    result = data.get("result")
    return isinstance(result, dict) and isinstance(result.get("projection"), dict) and result["projection"].get("account") is not None


async def bounded_body(request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 16384:
            raise ProError("request_invalid")
        body.extend(chunk)
    return bytes(body)


async def parse(request, model):
    raw = await bounded_body(request)
    try:
        return model.model_validate_json(raw)
    except ValidationError:
        exc = ProError("request_invalid")
        exc.command_hint = _command_hint(raw)
        raise exc from None


def _command_hint(raw):
    try:
        value = json.loads(raw)
        return str(UUID(str(value["command_id"]))) if isinstance(value, dict) else None
    except (ValueError, TypeError, KeyError):
        return None


def query(request, allowed=()):
    values = {}
    for key, value in request.query_params.multi_items():
        if key not in allowed or key in values or not value:
            raise ProError("request_invalid")
        values[key] = value
    return values


async def perform(request, current, operation, *, model=None, ref=None, allowed=(), operator=False):
    _refuse_until_lit(REVIEW_GROUPS_LIT if operator else member_lit())
    actor = str(current["id"])
    try:
        values = query(request, allowed)
        if operation == "me" and (values.get("context") in RETIRED_CONTEXTS or (
                values.get("context") == "diploma_view" and values.get("surface") != "web")):
            _refuse_until_lit(False)
        try:
            payload = await parse(request, model) if model else None
        except ProError as invalid:
            hint = getattr(invalid, "command_hint", None)
            if hint:
                async with pool.connection() as conn:
                    if await pro_repo.command(conn, actor, hint) is not None:
                        raise ProError("command_conflict") from None
            raise
        if not model and await bounded_body(request):
            raise ProError("request_invalid")
        kw = {"writable": writable(), "lit": True}
        async with pool.connection() as conn:
            async with conn.transaction():
                svc = ProService(conn)
                created = False
                if operation == "me":
                    family = values.get("course_family_id")
                    if values.get("context") != "diploma_view" or family is None or "attempt_id" in values:
                        raise ProError("request_invalid")
                    if not await pro_repo.family_exists(conn, uid(family)):
                        raise ProError("not_found")
                    data = await svc.projection(actor, context_ref=family, **kw)
                elif operation == "presentation":
                    data, created = await svc.acknowledge(actor, payload, **kw)
                elif operation == "answer":
                    data = await svc.answer(actor, payload, **kw)
                elif operation == "terms":
                    data = await svc.terms_current()
                elif operation == "submit":
                    data = await svc.submit(actor, ref, payload, **kw)
                elif operation == "command":
                    data = await svc.command_read(actor, ref, operator=operator, **kw)
                elif operation == "queue":
                    data = await svc.queue(actor, values.get("cursor"))
                elif operation == "review":
                    data = await svc.review_read(actor, ref)
                elif operation == "decide":
                    data, created = await svc.decide(actor, ref, payload)
                elif operation == "account":
                    data = await svc.account_read(actor, ref)
                elif operation == "suspend":
                    data, created = await svc.suspend(actor, ref, payload)
                elif operation == "reinstate":
                    data, created = await svc.reinstate(actor, ref, payload)
                elif operation == "accounts":
                    data = await svc.accounts(actor, status=values.get("status"), query=values.get("display_name_query"),
                                              cursor=values.get("cursor"))
                else:
                    raise ProError("not_found")
        if operation in ("answer", "suspend"):
            # A No or a suspension cancels an account that was asked for but not yet sent to Stripe.
            from ..services import connect_worker

            connect_worker.wakeup()
        return envelope(data, status=201 if created else 200, operator=operator)
    except ProError as exc:
        exc.operator = operator
        return error_response(exc)
    except DatabaseError:
        # Substrate diagnostics may carry private values; none crosses this boundary.
        exc = ProError("processing_unavailable")
        exc.operator = operator
        return error_response(exc)


# --- member surface (bundle M) ------------------------------------------------------

@router.get("/pro/me")
async def me(request: Request, current: AppEntryUser):
    return await perform(request, current, "me", allowed=("context", "attempt_id", "course_family_id", "surface"))


@router.post("/pro/presentations")
async def presentations(request: Request, current: AppEntryUser):
    return await perform(request, current, "presentation", model=ProPresentationWrite)


@router.post("/pro/answers")
async def answers(request: Request, current: AppEntryUser):
    return await perform(request, current, "answer", model=ProAnswerWrite)


@router.get("/pro/application-terms/current")
async def application_terms(request: Request, current: AppEntryUser):
    return await perform(request, current, "terms")


@router.post("/pro/applications/{application_ref}/submissions")
async def submissions(application_ref: str, request: Request, current: AppEntryUser):
    return await perform(request, current, "submit", ref=application_ref, model=ProApplicationSubmit)


@router.get("/pro/commands/{command_id}")
async def member_command(command_id: str, request: Request, current: AppEntryUser):
    return await perform(request, current, "command", ref=command_id)


@router.get("/pro/presentation-texts")
async def presentation_texts(request: Request):
    _refuse_until_lit(member_lit())
    try:
        query(request)
        if await bounded_body(request):
            raise ProError("request_invalid")
        return JSONResponse(texts.pro_bootstrap_bundle(), headers=HEADERS)
    except ProError as exc:
        return error_response(exc)


# --- reviewer surface (bundle O) ------------------------------------------------------

@operator_router.get("/pro/applications")
async def review_queue(request: Request, current: AppEntryUser):
    return await perform(request, current, "queue", allowed=("cursor",), operator=True)


@operator_router.get("/pro/applications/{application_ref}")
async def review_read(application_ref: str, request: Request, current: AppEntryUser):
    return await perform(request, current, "review", ref=application_ref, operator=True)


@operator_router.post("/pro/applications/{application_ref}/decisions")
async def review_decide(application_ref: str, request: Request, current: AppEntryUser):
    return await perform(request, current, "decide", ref=application_ref, model=ProReviewDecisionWrite, operator=True)


@operator_router.get("/pro/accounts")
async def accounts(request: Request, current: AdminEntryUser):
    return await perform(request, current, "accounts", allowed=("status", "display_name_query", "cursor"), operator=True)


@operator_router.get("/pro/accounts/{subject_ref}")
async def account(subject_ref: str, request: Request, current: AdminEntryUser):
    return await perform(request, current, "account", ref=subject_ref, operator=True)


@operator_router.post("/pro/accounts/{subject_ref}/suspensions")
async def suspensions(subject_ref: str, request: Request, current: AdminEntryUser):
    return await perform(request, current, "suspend", ref=subject_ref, model=ProSuspensionWrite, operator=True)


@operator_router.post("/pro/accounts/{subject_ref}/reinstatement-decisions")
async def reinstatement_decisions(subject_ref: str, request: Request, current: AdminEntryUser):
    return await perform(request, current, "reinstate", ref=subject_ref, model=ProReinstatementDecisionWrite, operator=True)


@operator_router.get("/pro/commands/{command_id}")
async def operator_command(command_id: str, request: Request, current: AppEntryUser):
    return await perform(request, current, "command", ref=command_id, operator=True)
