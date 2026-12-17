
import json
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from psycopg import Error as DatabaseError

from ..auth import AppEntryUser
from ..db import pool
from ..repositories import connect as connect_repo
from ..schemas.connect import (
    ConnectAccountRequestWrite,
    ConnectClosureDecisionWrite,
    ConnectClosureRequestWithdrawalWrite,
    ConnectClosureRequestWrite,
    ConnectCreationResumptionWrite,
    ConnectOnboardingLinkWrite,
    ConnectReviewWrite,
    ConnectStatusRefreshWrite,
)
from ..services import connect_account_service as connect
from ..services import connect_provider_adapter as adapter
from ..services import text_catalog_service as texts
from ..services.connect_account_service import ConnectError, ConnectService, uid

router = APIRouter(tags=["connect-account"])
operator_router = APIRouter(prefix="/operator", tags=["connect-operator"])
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
NOT_LIT_DETAIL = "connect_surface_not_lit"
CONTEXTS = ("final_exam_result", "requirements_view", "diploma_view", "teacher_settings")


def _refuse_until_lit(lit):
    if not lit:
        raise HTTPException(status_code=410, detail=NOT_LIT_DETAIL)


def writable():
    from ..config import settings

    return settings.capability_policy_runtime_posture != "ios_external_beta_readonly"


def error_response(exc):
    text = texts.connect_text("connect.error." + exc.code.removeprefix("connect_"))
    return JSONResponse(
        {"detail": {"code": exc.code, "facts": {}, "message": text}},
        status_code=exc.status_code,
        headers=HEADERS,
    )


def envelope(data, *, status=200, operator=False):
    return JSONResponse(
        jsonable_encoder({"data": data, "text_bundles": texts.connect_text_bundles(operator=operator)}),
        status_code=status,
        headers=HEADERS,
    )


async def bounded_body(request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 16384:
            raise ConnectError("request_invalid")
        body.extend(chunk)
    return bytes(body)


async def parse(request, model):
    raw = await bounded_body(request)
    try:
        value = json.loads(raw)
    except ValueError:
        raise ConnectError("request_invalid") from None
    if isinstance(value, dict) and any(k in value for k in ("return_url", "refresh_url", "url")):
        exc = ConnectError("request_invalid")
        exc.command_hint = _command_hint(value)
        raise exc
    try:
        return model.model_validate_json(raw)
    except ValidationError:
        exc = ConnectError("request_invalid")
        exc.command_hint = _command_hint(value)
        raise exc from None


def _command_hint(value):
    try:
        return str(UUID(str(value["command_id"]))) if isinstance(value, dict) else None
    except (ValueError, TypeError, KeyError):
        return None


def query(request, allowed=()):
    values = {}
    for key, value in request.query_params.multi_items():
        if key not in allowed or key in values or not value:
            raise ConnectError("request_invalid")
        values[key] = value
    return values


def _context_values(values):
    context = values.get("context")
    ref = values.get("context_ref")
    if context not in CONTEXTS or not ref:
        raise ConnectError("request_invalid")
    return context, ref


async def perform(request, current, operation, *, model=None, ref=None, allowed=(), operator=False, lit=None):
    if lit is None:
        lit = connect.OPERATOR_GROUPS_LIT if operator else (connect.MEMBER_GROUPS_LIT or connect.TEACHER_GROUPS_LIT)
    _refuse_until_lit(lit)
    actor = str(current["id"])
    try:
        if operator:
            # Authorize before inspecting a body or command id. Services also check under lock.
            async with pool.connection() as conn:
                await ConnectService(conn).operator(actor, read_only=operation in ("list", "account"))
        values = query(request, allowed)
        try:
            payload = await parse(request, model) if model else None
        except ConnectError as invalid:
            hint = getattr(invalid, "command_hint", None)
            if hint:
                async with pool.connection() as conn:
                    if await connect_repo.command(conn, actor, hint) is not None:
                        raise ConnectError("command_conflict") from None
            raise
        if not model and await bounded_body(request):
            raise ConnectError("request_invalid")
        if not operator and not connect.MEMBER_GROUPS_LIT:
            # Independent teacher preparation must not light the learner's Pro posts.
            context = payload.context if payload is not None and hasattr(payload, "context") else values.get("context")
            if operation != "command" and context != "teacher_settings":
                _refuse_until_lit(False)
            async with pool.connection() as conn:
                subject = await connect_repo.subject(conn, actor)
            if not subject or subject["role"] != "teacher" or subject["deletion_state"] != "active":
                raise ConnectError("not_found")
        kw = {"writable": writable()}
        created = False
        if operation == "link":
            data = await _link(actor, payload, **kw)
            created = True
        elif operation == "refresh":
            data = await _refresh(actor, payload, **kw)
        else:
            async with pool.connection() as conn:
                async with conn.transaction():
                    svc = ConnectService(conn)
                    if operation == "me":
                        context, context_ref = _context_values(values)
                        if not await svc.context_ref_known(actor, context, context_ref):
                            raise ConnectError("not_found")
                        data = await svc.step(actor, context, uid(context_ref), lit=True, **kw)
                    elif operation == "create":
                        data, created = await svc.prepare_account(actor, payload, **kw)
                    elif operation == "closure_request":
                        data = await svc.closure_request(actor, payload, **kw)
                    elif operation == "closure_withdraw":
                        data = await svc.closure_withdrawal(actor, payload, **kw)
                    elif operation == "command":
                        data = await svc.command_read(actor, ref, **kw)
                    elif operation == "list" and "view" in values:
                        if values != {"view": "navigation"}:
                            raise ConnectError("request_invalid")
                        await svc.operator(actor, read_only=True)
                        data = {"navigation_label": svc.t("connect.operator.list.title")}
                    elif operation == "list":
                        data = await svc.list(actor, queue=values.get("queue"), name=values.get("name"), cursor=values.get("cursor"))
                    elif operation == "account":
                        data = await svc.account_read(actor, ref)
                    elif operation == "resume":
                        data, created = await svc.resume(actor, ref, payload)
                    elif operation == "review":
                        data, created = await svc.review(actor, ref, payload)
                    elif operation == "decision":
                        data, created = await svc.closure_decision(actor, ref, payload)
                    elif operation == "operator_command":
                        data = await svc.operator_command_read(actor, ref)
                    else:
                        raise ConnectError("not_found")
            if created or operation in ("resume", "review", "decision"):
                from ..services import connect_worker

                connect_worker.wakeup()
        return envelope(data, status=201 if created else 200, operator=operator)
    except ConnectError as exc:
        return error_response(exc)
    except DatabaseError:
        return error_response(ConnectError("processing_unavailable"))


async def _link(actor, write, *, writable):
    """C5A-S03b: admission under the lock, the provider call outside it, the journal after it."""
    async with pool.connection() as conn:
        async with conn.transaction():
            binding = await ConnectService(conn).link_admission(actor, write, writable=writable)
            provider_account_id = binding["provider_account_id"]
    urls = adapter.return_urls(write.context, str(write.context_ref))
    try:
        url = await adapter.PROVIDER.create_link(adapter.account_link_payload(provider_account_id, urls))
    except adapter.ProviderUnavailable:
        raise ConnectError("provider_unavailable") from None
    async with pool.connection() as conn:
        async with conn.transaction():
            return await ConnectService(conn).link_issue(actor, write, binding, url)


async def _refresh(actor, write, *, writable):
    """C5A-S03c: a fresh read through the account guard, bounded by the minimum interval."""
    async with pool.connection() as conn:
        async with conn.transaction():
            projection, binding, replayed = await ConnectService(conn).refresh_admission(actor, write, writable=writable)
    if replayed:
        return projection
    read = None
    if binding is not None:
        read = await adapter.PROVIDER.retrieve_account(binding["provider_account_id"])
        if read.kind == "unknown":
            raise ConnectError("provider_unavailable")
    async with pool.connection() as conn:
        async with conn.transaction():
            return await ConnectService(conn).refresh_record(actor, write, binding, read, writable=writable)


# --- member surface (bundle M) ------------------------------------------------------

@router.get("/connect-account/me")
async def me(request: Request, current: AppEntryUser):
    return await perform(request, current, "me", allowed=("context", "context_ref"))


@router.post("/connect-account/onboarding-links")
async def onboarding_links(request: Request, current: AppEntryUser):
    return await perform(request, current, "link", model=ConnectOnboardingLinkWrite)


@router.post("/connect-account/status-refreshes")
async def status_refreshes(request: Request, current: AppEntryUser):
    return await perform(request, current, "refresh", model=ConnectStatusRefreshWrite)


@router.get("/connect-account/commands/{command_id}")
async def member_command(command_id: str, request: Request, current: AppEntryUser):
    return await perform(request, current, "command", ref=command_id)


@router.post("/connect-account/teacher-requests")
async def teacher_requests(request: Request, current: AppEntryUser):
    return await perform(request, current, "create", model=ConnectAccountRequestWrite)


@router.get("/connect-account/texts")
async def connect_texts(request: Request):
    _refuse_until_lit(connect.MEMBER_GROUPS_LIT or connect.TEACHER_GROUPS_LIT)
    try:
        query(request)
        if await bounded_body(request):
            raise ConnectError("request_invalid")
        return JSONResponse(texts.connect_bootstrap_bundle(), headers=HEADERS)
    except ConnectError as exc:
        return error_response(exc)


@router.post("/connect-account/closure-requests")
async def closure_requests(request: Request, current: AppEntryUser):
    return await perform(request, current, "closure_request", model=ConnectClosureRequestWrite)


@router.post("/connect-account/closure-request-withdrawals")
async def closure_request_withdrawals(request: Request, current: AppEntryUser):
    return await perform(request, current, "closure_withdraw", model=ConnectClosureRequestWithdrawalWrite)


# --- operator surface (bundle O) ------------------------------------------------------

@operator_router.get("/connect-accounts")
async def operator_list(request: Request, current: AppEntryUser):
    return await perform(request, current, "list", allowed=("queue", "name", "cursor", "view"), operator=True)


@operator_router.get("/connect-accounts/commands/{command_id}")
async def operator_command(command_id: str, request: Request, current: AppEntryUser):
    return await perform(request, current, "operator_command", ref=command_id, operator=True)


@operator_router.post("/connect-accounts/{subject_ref}/creation-resumptions")
async def creation_resumptions(subject_ref: str, request: Request, current: AppEntryUser):
    return await perform(request, current, "resume", ref=subject_ref, model=ConnectCreationResumptionWrite, operator=True)


@operator_router.get("/connect-accounts/{subject_ref}")
async def operator_account(subject_ref: str, request: Request, current: AppEntryUser):
    return await perform(request, current, "account", ref=subject_ref, operator=True)


@operator_router.post("/connect-accounts/{subject_ref}/reviews")
async def reviews(subject_ref: str, request: Request, current: AppEntryUser):
    return await perform(request, current, "review", ref=subject_ref, model=ConnectReviewWrite, operator=True,
                         lit=connect.DECISION_GROUPS_LIT)


@operator_router.post("/connect-accounts/{subject_ref}/closure-decisions")
async def closure_decisions(subject_ref: str, request: Request, current: AppEntryUser):
    return await perform(request, current, "decision", ref=subject_ref, model=ConnectClosureDecisionWrite, operator=True,
                         lit=connect.DECISION_GROUPS_LIT)
