"""C3 S02o–v and exact A12 staff read. Private bytes follow outer COMMIT."""

from fastapi import APIRouter, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from psycopg import Error as DatabaseError
from psycopg.pq import TransactionStatus
from ..permissions import AdminEntryUser, AppEntryUser, TeacherEntryUser
from ..db import pool
from ..schemas.practice_reports import (
    ConfirmationWrite,
    ConfirmationCorrection,
    PracticeApprovalWrite,
    ReflectionWrite,
)
from ..services.practice_report_service import PracticeReportService, ReportError
from ..services import credential_service, pro_activation_consumer, practice_access
from ..services.practice_booking_service import PracticeError, uid, t
from ..services import text_catalog_service as texts
from .practice_bookings import query

router = APIRouter(tags=["practice"])
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def error_response(exc):
    message = (
        t("bootstrap.operator.load_failed")
        if exc.code == "practice_report_read_unavailable"
        else t("error." + exc.code.removeprefix("practice_"))
    )
    return JSONResponse(
        {"detail": {"code": exc.code, "facts": {}, "message": message}},
        status_code=exc.status_code,
        headers=HEADERS,
    )


def database_error(exc, *, staff=False):
    # Only complete known constants are inspected. No SQL tuple, query, value,
    # diagnostic detail or exception string crosses either logs or HTTP.
    primary = getattr(getattr(exc, "diag", None), "message_primary", None)
    suffix = {
        "practice_not_found": "not_found",
        "dpp_report_terminal": "not_found",
        "dpp_report_command_conflict": "command_conflict",
        "dpp_report_revision_conflict": "revision_conflict",
        "dpp_report_answers_invalid": "request_invalid",
        "dpp_report_variant_invalid": "request_invalid",
        "dpp_report_field_invalid": "request_invalid",
        "dpp_report_value_invalid": "request_invalid",
        "dpp_report_field_closed": "field_closed",
        "dpp_report_policy_unavailable": "report_read_unavailable",
        "practice_report_read_unavailable": "report_read_unavailable",
    }.get(primary, "report_read_unavailable" if staff else "processing_unavailable")
    return ReportError(suffix)


async def body(request, model=None):
    content = bytearray()
    async for chunk in request.stream():
        # Transport budget, not an invented per-answer character limit.
        if len(content) + len(chunk) > 2 * 1024 * 1024:
            raise ReportError("request_invalid")
        content.extend(chunk)
    if model is None:
        if content:
            raise ReportError("request_invalid")
        return None
    try:
        if hasattr(model, "model_validate_json"):
            return model.model_validate_json(bytes(content))
        return model.validate_json(bytes(content))
    except ValidationError:
        raise ReportError("request_invalid") from None


def envelope(data, *, recipient=False, teacher=False, staff=False):
    bundle = (
        "practice.recipient.v1"
        if recipient
        else (
            "practice.operator.v1"
            if staff
            else ("practice.studio.v1" if teacher else "practice.member.v1")
        )
    )
    bundles = [texts.get_bundle(bundle, "sv-SE")]
    if data.get("schema") in (
        "C3_FAMILY_REFLECTION_VIEW_V2",
        "C3_STAFF_REFLECTION_READ_V1",
    ):
        from ..services.practice_reflection_registry import CURRENT_HI_REFS

        bundles.append(
            texts.get_bundle(
                "practice.reflection.variants.v2"
                if data["template_ref"] in CURRENT_HI_REFS
                else "practice.reflection.variants.v1",
                "sv-SE",
            )
        )
    return JSONResponse(
        jsonable_encoder({"data": data, "text_bundles": bundles}), headers=HEADERS
    )


async def perform(
    request,
    current,
    operation,
    *,
    booking=None,
    response=None,
    receipt=None,
    family=None,
    case=None,
    report=None,
    revision=None,
    round_ref=None,
    model=None,
):
    staff = operation == "staff"
    try:
        if operation in ("teacher_approve", "teacher_failed_sessions"):
            practice_access.require_open()
        values = query(request, ("cursor",) if operation == "teacher_list" else ())
        # A malformed exact staff target is deliberately indistinguishable from
        # an absent one. Auth/registry posture ran before any parse or DB access.
        booking = uid(booking) if booking is not None else None
        response = uid(response) if response is not None else None
        receipt = uid(receipt) if receipt is not None else None
        family = uid(family) if family is not None else None
        case = uid(case) if case is not None else None
        report = uid(report) if report is not None else None
        revision = uid(revision) if revision is not None else None
        round_ref = uid(round_ref) if round_ref is not None else None
        payload = await body(request, model)
        actor = uid(current["id"])
        async with pool.connection() as conn:
            if conn.info.transaction_status != TransactionStatus.IDLE:
                raise ReportError(
                    "report_read_unavailable"
                    if operation
                    in ("staff", "reflection", "teacher_reflection", "reflection_write")
                    else "processing_unavailable"
                )
            # M05: the issuer is bound to the Q transaction; GET paths never issue.
            service = PracticeReportService(
                conn, issuer=credential_service.issue_on_last_qualification
            )
            if staff:
                data = await service.staff_read_after_commit(
                    actor, case, report, revision
                )
            elif operation == "teacher_approve":
                # The approval and, when it completes the requirement list, the diploma
                # commit together; the issuer is the same one the last response uses.
                async with conn.transaction():
                    data, _ = await service.approve_practice(
                        actor, family, round_ref, payload.command_id
                    )
                if data["diploma_issued"]:
                    pro_activation_consumer.wakeup()
            elif operation in ("response_write", "correction"):
                async with conn.transaction():
                    data, replay = await service.response_write(
                        actor,
                        response or booking,
                        payload,
                        correction=operation == "correction",
                    )
                # R exists independently of Q. A technical Q failure never loses
                # the accepted response, renews its timestamp or emits false counted.
                if data.get("receipt_ref"):
                    try:
                        async with conn.transaction():
                            await service.process_receipt(data["receipt_ref"])
                    except DatabaseError as exc:
                        # A database failure at Q (including a deferred guard at commit) keeps the
                        # durable continuation for the worker; observable by class only.
                        credential_service.log_issuance_failed(type(exc).__name__)
                    except Exception as exc:  # noqa: BLE001 - closed class only; M04's dispatcher owns the retry
                        credential_service.log_issuance_failed(type(exc).__name__)
                    else:
                        pro_activation_consumer.wakeup()
                    async with conn.transaction():
                        data = await service.response_receipt(
                            actor, data["receipt_ref"]
                        )
            else:
                async with conn.transaction():
                    if operation == "response":
                        data = await service.response_read(actor, booking)
                    elif operation == "receipt":
                        data = await service.response_receipt(actor, receipt)
                    elif operation == "reflection":
                        data = await service.reflection_read(actor, booking)
                    elif operation == "reflection_write":
                        data, _ = await service.reflection_write(
                            actor, booking, payload
                        )
                    elif operation == "teacher_reflection":
                        data = await service.reflection_read(
                            actor, booking, teacher_family=family
                        )
                    elif operation == "teacher_failed_sessions":
                        data = await service.failed_sessions(actor)
                    elif operation == "teacher_list":
                        data = await service.teacher_list(
                            actor, family, values.get("cursor")
                        )
                    else:
                        raise ReportError("not_found")
        # A deferred audit failure prevents reaching this line. Never stream.
        return envelope(
            data,
            recipient=operation
            in ("response", "response_write", "correction", "receipt"),
            teacher=operation.startswith("teacher"),
            staff=staff,
        )
    except PracticeError as exc:
        return error_response(exc)
    except DatabaseError as exc:
        return error_response(database_error(exc, staff=staff))


@router.get("/practice/bookings/{booking_ref}/response")
async def response_read(booking_ref: str, request: Request, current: AppEntryUser):
    return await perform(request, current, "response", booking=booking_ref)


@router.post("/practice/bookings/{booking_ref}/responses")
async def response_write(booking_ref: str, request: Request, current: AppEntryUser):
    return await perform(
        request, current, "response_write", booking=booking_ref, model=ConfirmationWrite
    )


@router.post("/practice/responses/{response_ref}/corrections")
async def response_correction(
    response_ref: str, request: Request, current: AppEntryUser
):
    return await perform(
        request,
        current,
        "correction",
        response=response_ref,
        model=ConfirmationCorrection,
    )


@router.get("/practice/response-receipts/{receipt_ref}")
async def response_receipt(receipt_ref: str, request: Request, current: AppEntryUser):
    return await perform(request, current, "receipt", receipt=receipt_ref)


@router.get("/practice/bookings/{booking_ref}/reflection")
async def reflection_read(booking_ref: str, request: Request, current: AppEntryUser):
    return await perform(request, current, "reflection", booking=booking_ref)


@router.post("/practice/bookings/{booking_ref}/reflection/versions")
async def reflection_write(booking_ref: str, request: Request, current: AppEntryUser):
    return await perform(
        request, current, "reflection_write", booking=booking_ref, model=ReflectionWrite
    )


@router.get("/studio/course-families/{family_id}/practice")
async def teacher_list(family_id: str, request: Request, current: TeacherEntryUser):
    return await perform(request, current, "teacher_list", family=family_id)


@router.post("/studio/course-families/{family_id}/practice/rounds/{round_ref}/approval")
async def teacher_approve(
    family_id: str, round_ref: str, request: Request, current: TeacherEntryUser
):
    return await perform(
        request,
        current,
        "teacher_approve",
        family=family_id,
        round_ref=round_ref,
        model=PracticeApprovalWrite,
    )


@router.get("/operator/practice/failed-sessions")
async def failed_sessions(request: Request, current: AdminEntryUser):
    return await perform(request, current, "teacher_failed_sessions")


@router.get(
    "/studio/course-families/{family_id}/practice/bookings/{booking_ref}/reflection"
)
async def teacher_reflection(
    family_id: str, booking_ref: str, request: Request, current: TeacherEntryUser
):
    return await perform(
        request, current, "teacher_reflection", family=family_id, booking=booking_ref
    )


@router.get(
    "/practice/report-access/cases/{case_ref}/reports/{report_ref}/revisions/{revision_ref}"
)
async def staff_reflection(
    case_ref: str,
    report_ref: str,
    revision_ref: str,
    request: Request,
    current: AppEntryUser,
):
    return await perform(
        request,
        current,
        "staff",
        case=case_ref,
        report=report_ref,
        revision=revision_ref,
    )
