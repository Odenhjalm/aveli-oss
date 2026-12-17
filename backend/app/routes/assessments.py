
from __future__ import annotations
from ..services.diploma_requirements import DiplomaRequirementsError

from typing import Any, Mapping
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from psycopg import Error as DatabaseError
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from .. import schemas
from ..auth import AppEntryUser
from ..repositories import assessment_attempts as attempts_repo
from ..repositories import assessments as assessments_repo
from ..services import (
    assessment_attempt_service,
    assessment_gate_service,
    assessment_lighting,
    assessment_presentation_service as presentation,
    assessment_surface_service as surface,
    courses_service,
    credential_service,
    text_catalog_service,
)

router = APIRouter(tags=["assessments"])

ACCESS_DENIED_DETAIL = "assessment_access_denied"
COURSE_NOT_FOUND_DETAIL = "course_not_found"
FAMILY_NOT_FOUND_DETAIL = "course_family_not_found"
ASSESSMENT_NOT_FOUND_DETAIL = "assessment_not_found"
ATTEMPT_NOT_FOUND_DETAIL = "attempt_not_found"
ATTEMPT_NOT_SUBMITTED_CODE = "attempt_not_submitted"
CONDUCT_TEXT_VERSION_UNKNOWN_CODE = "conduct_text_version_unknown"

COOLDOWN_HOURS = int(assessment_attempt_service.DIPLOMA_COOLDOWN.total_seconds() // 3600)


def _with_bundle(
    payload: Mapping[str, Any], *extra_bundle_ids: str, status_code: int = 200,
) -> JSONResponse:
    body = text_catalog_service.attach_text_bundles(
        jsonable_encoder(payload),
        [text_catalog_service.ASSESSMENT_LEARNER_BUNDLE_ID, *extra_bundle_ids],
        text_catalog_service.DEFAULT_LOCALE,
    )
    return JSONResponse(body, status_code=status_code, headers={"Cache-Control": "no-store"})


async def _course_target(user_id: str, assessment: Mapping[str, Any]) -> dict[str, str] | None:
    course_id = assessment.get("course_id")
    if course_id is None and assessment.get("scope") == "family":
        family_id = assessment.get("course_family_id")
        course = (await assessments_repo.resolve_family_last_course(course_family_id=str(family_id))
                  if family_id is not None else None)
        course_id = course.get("id") if course else None
    if course_id is None:
        return None
    access = await courses_service.read_canonical_course_access(user_id, str(course_id))
    if access.get("course") is None or not access.get("can_access"):
        return None
    return {"course_id": str(course_id)}


async def _attempt_state_payload(overview: Mapping[str, Any], user_id: str) -> dict[str, Any]:
    payload = await surface.family_attempt_state_payload(overview)
    target = await _course_target(user_id, {"scope": "family", "course_family_id": overview["course_family_id"]})
    payload["course_target"] = target
    for card in [payload.get("open_attempt"), *payload["closures"]]:
        if card is not None:
            card["course_target"] = target
    return payload


async def _lifecycle_with_bundles(
    lifecycle: Mapping[str, Any], *, user_id: str, status_code: int = 200
) -> JSONResponse:
    try:
        payload = await surface.family_attempt_payload(lifecycle)
        payload["course_target"] = await _course_target(user_id, lifecycle["attempt"])
        extras = [text_catalog_service.CREDENTIAL_BUNDLE_ID] if payload.get("credential") is not None else []
        return _with_bundle(payload, *extras, status_code=status_code)
    except (text_catalog_service.TextCatalogError, credential_service.CredentialResultUnavailableError):
        raise _domain_error("assessment_result_unavailable", 409) from None


async def _result_with_bundles(
    result: Mapping[str, Any], assessment: Mapping[str, Any], *, user_id: str
) -> JSONResponse:
    """A graded result with the learner bundle and, when a diploma was issued with it,
    `credential.v1` for the diploma screen (E-6, T-E05)."""
    try:
        result = await surface.result_payload(result, assessment=assessment)
        result["course_target"] = await _course_target(user_id, assessment)
        if result.get("credential") is not None:
            return _with_bundle(result, text_catalog_service.CREDENTIAL_BUNDLE_ID)
        return _with_bundle(result)
    except (text_catalog_service.TextCatalogError, credential_service.CredentialResultUnavailableError):
        # A committed outcome stays committed even when its display source has
        # disappeared. Do not fabricate guidance or expose catalog internals.
        from ..services.assessment_integrity_triage import record_integrity_refusal
        correlation = record_integrity_refusal(
            operation="result", violation_class="historical_result",
            assessment_id=assessment.get("id"), attempt_id=result.get("attempt_id"),
        )
        raise _domain_error("assessment_result_unavailable", 409, correlation_id=correlation) from None


def _domain_error(code: str, status_code: int, **facts: Any) -> HTTPException:
    text_id = {
        COURSE_NOT_FOUND_DETAIL: "assessment.learner.refused.assessment_not_found",
        FAMILY_NOT_FOUND_DETAIL: "assessment.learner.refused.assessment_not_found",
        ATTEMPT_NOT_FOUND_DETAIL: "assessment.learner.refused.assessment_not_found",
        ACCESS_DENIED_DETAIL: "assessment.learner.refused.access_denied",
        "attempt_scope_invalid": "assessment.learner.refused.access_denied",
        "version_missing": "assessment.learner.administration.version_not_approved",
        "diploma_not_ready": "assessment.learner.administration.title",
        "family_not_diploma_eligible": "assessment.learner.administration.title",
        "bank_too_small": "assessment.learner.administration.bank_too_small",
        "aveli_part_missing": "assessment.learner.administration.aveli_part_missing",
        "assessment_integrity_invalid": "assessment.learner.refused.assessment_integrity_invalid",
        "assessment_result_unavailable": "assessment.learner.result.load_failed",
    }.get(code, f"assessment.learner.refused.{code}")
    args = (
        {"tidpunkt": presentation.format_datetime(facts["next_attempt_at"])}
        if code == "cooldown_active" else None
    )
    try:
        detail = presentation.compose_refusal(code, text_id=text_id, facts=facts, message_args=args)
    except text_catalog_service.TextCatalogError:
        if code != "assessment_result_unavailable":
            raise
        # A broken catalog cannot render its own error. Preserve the controlled
        # machine outcome for the client's already loaded recovery presentation.
        detail = {"code": code, "facts": dict(facts)}
    # Keep existing machine fields available during the render-only client cutover.
    detail.update(jsonable_encoder(facts))
    return HTTPException(
        status_code=status_code, detail=jsonable_encoder(detail), headers={"Cache-Control": "no-store"}
    )


def _refusal(exc: assessment_attempt_service.AssessmentAttemptRefusedError) -> HTTPException:
    code = 403 if exc.reason == "access_denied" else 422 if exc.reason == CONDUCT_TEXT_VERSION_UNKNOWN_CODE else 409
    return _domain_error(exc.reason, code, **exc.payload)


def _canonical_uuid(value: str, *, missing_code: str) -> str:
    """Use one identity for database lookup and replay request hashes."""
    try:
        return str(UUID(value))
    except ValueError:
        raise _domain_error(missing_code, 404) from None


async def _assessment_for_attempt(attempt: Mapping[str, Any]) -> dict[str, Any]:
    version = await assessments_repo.get_version(version_id=str(attempt["version_id"]))
    assessment = (
        await assessments_repo.get_assessment(assessment_id=str(version["assessment_id"]))
        if version is not None else None
    )
    if assessment is None:
        raise _domain_error(ATTEMPT_NOT_FOUND_DETAIL, 404)
    return assessment


async def _require_course_access(user_id: str, course_id: str, *, conn: Any | None = None) -> dict[str, Any]:
    access = await courses_service.read_canonical_course_access(user_id, course_id, conn=conn)
    if access.get("course") is None:
        raise _domain_error(COURSE_NOT_FOUND_DETAIL, 404)
    if not access.get("can_access"):
        raise _domain_error(ACCESS_DENIED_DETAIL, 403)
    return access


async def _require_family_access(user_id: str, course_family_id: str, *, conn: Any | None = None) -> None:
    courses = await assessments_repo.list_family_premium_courses(course_family_id=course_family_id, conn=conn)
    if not courses:
        raise _domain_error(FAMILY_NOT_FOUND_DETAIL, 404)
    for course in courses:
        access = await courses_service.read_canonical_course_access(user_id, str(course["id"]), conn=conn)
        if access.get("can_access"):
            return
    raise _domain_error(ACCESS_DENIED_DETAIL, 403)


async def _require_placement_access(user_id: str, assessment: Mapping[str, Any], *, conn: Any | None = None) -> None:
    if str(assessment.get("scope")) == "family":
        await _require_family_access(user_id, str(assessment["course_family_id"]), conn=conn)
    else:
        await _require_course_access(user_id, str(assessment["course_id"]), conn=conn)


async def _family_state_for(user_id: str, family_id: str) -> dict[str, Any]:
    family_id = _canonical_uuid(family_id, missing_code=FAMILY_NOT_FOUND_DETAIL)
    try:
        overview = await assessment_attempt_service.read_family_state(
            user_id=user_id, course_family_id=family_id,
        )
    except DiplomaRequirementsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail(), headers={"Cache-Control": "no-store"}) from None
    except assessment_attempt_service.AssessmentAttemptRefusedError as exc:
        raise _refusal(exc) from exc
    if not overview.pop("has_history", False):
        await _require_family_access(user_id, family_id)
    return overview


async def _attach_attempt_state(payload: dict[str, Any], user_id: str, family_id: str) -> None:
    try:
        overview = await _family_state_for(user_id, family_id)
        payload["attempt_state"] = await _attempt_state_payload(overview, user_id)
    except text_catalog_service.TextCatalogError:
        raise _domain_error("assessment_result_unavailable", 409) from None
    payload.pop("next_attempt_at", None)
    payload["presentation"].pop("cooldown", None)
    if overview.get("next_attempt_at") is not None:
        payload["next_attempt_at"] = overview["next_attempt_at"]
        payload["presentation"]["cooldown"] = presentation.render_text(
            "assessment.learner.diploma.cooldown",
            facts={"tidpunkt": presentation.format_datetime(overview["next_attempt_at"])},
        )


async def _attempt_for(user_id: str, attempt_id: str) -> dict[str, Any]:
    attempt_id = _canonical_uuid(attempt_id, missing_code=ATTEMPT_NOT_FOUND_DETAIL)
    attempt = await attempts_repo.get_attempt(attempt_id=attempt_id)
    if attempt is None or str(attempt["user_id"]) != user_id:
        raise _domain_error(ATTEMPT_NOT_FOUND_DETAIL, 404)
    version = await assessments_repo.get_version(version_id=str(attempt["version_id"]))
    assessment = (
        await assessments_repo.get_assessment(assessment_id=str(version["assessment_id"]))
        if version is not None
        else None
    )
    if assessment is None:
        raise _domain_error(ATTEMPT_NOT_FOUND_DETAIL, 404)
    if str(assessment.get("scope")) != "family":
        await _require_placement_access(user_id, assessment)
    return attempt


def _assessment_shape(assessment: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": str(assessment["id"]),
        "scope": str(assessment["scope"]),
        "title": assessment.get("title"),
        "course_id": str(assessment["course_id"]) if assessment.get("course_id") else None,
        "lesson_id": str(assessment["lesson_id"]) if assessment.get("lesson_id") else None,
        "served_question_count": int(assessment["served_question_count"]),
    }


def _version_shape(version: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if version is None:
        return None
    return {"id": str(version["id"]), "version": int(version["version"])}


@router.get("/assessments/presentation-texts")
async def read_presentation_texts():
    assessment_lighting.refuse_until_lit()
    return JSONResponse(
        {"text_bundles": presentation.public_presentation_bundles()},
        headers={"Cache-Control": "public, max-age=300"},
    )


@router.get("/courses/{course_id}/assessments")
async def list_course_assessments(course_id: str, current: AppEntryUser):
    assessment_lighting.refuse_until_lit()
    course_id = _canonical_uuid(course_id, missing_code=COURSE_NOT_FOUND_DETAIL)
    user_id = str(current["id"])
    await _require_course_access(user_id, course_id)
    # ACA02 §3 *Last course*, §5.1: the family facts are computed once for both surfaces
    # (`family_facts`): the last course is the step with the highest position, or, once
    # the diploma test has a published version, the last step whose lessons lie in that
    # version's lesson set; the diploma row lives on that course page (E-4). Facts, not a
    # derivation the client could make on its own. Every new field is optional for it.
    facts = await assessments_repo.family_facts(course_id=course_id)
    rows = await surface.course_rows(user_id=user_id, course_id=course_id, family=facts)
    return _with_bundle({
        "course_id": course_id,
        "course_family_id": facts["course_family_id"],
        "is_family_last_course": facts["is_last_course"],
        "diploma_pointer": await surface.diploma_pointer(facts=facts, rows=rows),
        "assessments": rows,
    })


def _gate_with_bundles(payload: Mapping[str, Any]) -> JSONResponse:
    extras = []
    if payload["state"] == assessment_gate_service.GATE_READY:
        extras.append(text_catalog_service.CREDENTIAL_CONDUCT_BUNDLE_ID)
    if payload.get("credential") is not None:
        extras.append(text_catalog_service.CREDENTIAL_BUNDLE_ID)
    try:
        return _with_bundle(payload, *extras)
    except text_catalog_service.TextCatalogError:
        raise _domain_error("assessment_result_unavailable", 409) from None


async def _diploma_gate_payload(*, user_id: str, course_family_id: str) -> dict[str, Any] | None:
    try:
        return await surface.diploma_gate_payload(user_id=user_id, course_family_id=course_family_id)
    except DiplomaRequirementsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail(), headers={"Cache-Control": "no-store"}) from None
    except assessment_attempt_service.AssessmentAttemptRefusedError as exc:
        raise _refusal(exc) from exc
    except (text_catalog_service.TextCatalogError, credential_service.CredentialResultUnavailableError):
        raise _domain_error("assessment_result_unavailable", 409) from None


@router.get("/course-families/{family_id}/diploma-gate")
async def read_diploma_gate(family_id: str, current: AppEntryUser):
    assessment_lighting.refuse_until_lit()
    family_id = _canonical_uuid(family_id, missing_code=FAMILY_NOT_FOUND_DETAIL)
    user_id = str(current["id"])
    await _require_family_access(user_id, family_id)
    payload = await _diploma_gate_payload(user_id=user_id, course_family_id=family_id)
    if payload is None:
        raise _domain_error(ASSESSMENT_NOT_FOUND_DETAIL, 404)
    await _attach_attempt_state(payload, user_id, family_id)
    return _gate_with_bundles(payload)


@router.get("/course-families/{family_id}/diploma-attempt-state")
async def read_diploma_attempt_state(family_id: str, current: AppEntryUser):
    assessment_lighting.refuse_until_lit()
    overview = await _family_state_for(str(current["id"]), family_id)
    try:
        payload = await _attempt_state_payload(overview, str(current["id"]))
    except text_catalog_service.TextCatalogError:
        raise _domain_error("assessment_result_unavailable", 409) from None
    return _with_bundle(payload)


@router.get("/assessments/{assessment_id}/context")
async def read_assessment_context(assessment_id: str, current: AppEntryUser):
    assessment_lighting.refuse_until_lit()
    assessment_id = _canonical_uuid(assessment_id, missing_code=ASSESSMENT_NOT_FOUND_DETAIL)
    assessment = await assessments_repo.get_assessment(assessment_id=assessment_id)
    if assessment is None:
        raise _domain_error(ASSESSMENT_NOT_FOUND_DETAIL, 404)
    user_id = str(current["id"])
    await _require_placement_access(user_id, assessment)
    if str(assessment.get("status")) == "retired":
        raise _domain_error("assessment_retired", 409)
    if str(assessment["scope"]) == "family":
        gate = await _diploma_gate_payload(
            user_id=user_id, course_family_id=str(assessment["course_family_id"])
        )
        if gate is not None:
            await _attach_attempt_state(gate, user_id, str(assessment["course_family_id"]))
    else:
        rows = await surface.course_rows(user_id=user_id, course_id=str(assessment["course_id"]))
        gate = next((row for row in rows if row["assessment"]["id"] == str(assessment["id"])), None)
    if gate is None:
        raise _domain_error("version_missing", 409)
    payload = {
        "assessment_id": str(assessment["id"]),
        "scope": str(assessment["scope"]),
        "course_id": str(assessment["course_id"]) if assessment.get("course_id") else None,
        "course_family_id": str(assessment["course_family_id"]),
        "lesson_id": str(assessment["lesson_id"]) if assessment.get("lesson_id") else None,
        "version": gate.get("version"),
        "gate": gate,
        "presentation": gate["presentation"],
        "course_target": await _course_target(user_id, assessment),
    }
    extras = []
    if str(assessment["scope"]) == "family" and gate["state"] == assessment_gate_service.GATE_READY:
        extras.append(text_catalog_service.CREDENTIAL_CONDUCT_BUNDLE_ID)
    if gate.get("credential") is not None:
        extras.append(text_catalog_service.CREDENTIAL_BUNDLE_ID)
    try:
        return _with_bundle(payload, *extras)
    except text_catalog_service.TextCatalogError:
        raise _domain_error("assessment_result_unavailable", 409) from None


@router.post("/assessments/{assessment_id}/attempts", status_code=status.HTTP_201_CREATED)
async def start_attempt(
    assessment_id: str,
    current: AppEntryUser,
    payload: schemas.AssessmentAttemptStartRequest | None = None,
):
    assessment_lighting.refuse_until_lit()
    user_id = str(current["id"])
    assessment_id = _canonical_uuid(assessment_id, missing_code=ASSESSMENT_NOT_FOUND_DETAIL)
    assessment = await assessments_repo.get_assessment(assessment_id=assessment_id)
    if assessment is None:
        raise _domain_error(ASSESSMENT_NOT_FOUND_DETAIL, 404)
    is_family = str(assessment["scope"]) == "family"
    if not is_family:
        await _require_placement_access(user_id, assessment)
    conduct_text_version = payload.conduct_text_version if payload is not None else None
    if (
        not is_family and conduct_text_version is not None
        and conduct_text_version != text_catalog_service.CREDENTIAL_CONDUCT_TEXT_VERSION
    ):
        raise _domain_error(
            CONDUCT_TEXT_VERSION_UNKNOWN_CODE,
            422,
            conduct_text_version=text_catalog_service.CREDENTIAL_CONDUCT_TEXT_VERSION,
        )

    async def new_start_access(*, assessment: Mapping[str, Any], conn: Any) -> None:
        await _require_placement_access(user_id, assessment, conn=conn)

    try:
        started = await assessment_attempt_service.start(
            user_id=user_id,
            assessment_id=assessment_id,
            conduct_accepted=conduct_text_version is not None,
            command_id=str(payload.command_id) if payload is not None and payload.command_id is not None else None,
            conduct_text_version=conduct_text_version,
            restart_target=payload.restart_target.model_dump(mode="json") if payload and payload.restart_target else None,
            new_start_access=new_start_access if is_family else None,
        )
    except DiplomaRequirementsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail(), headers={"Cache-Control": "no-store"}) from None
    except assessment_attempt_service.AssessmentAttemptRefusedError as exc:
        raise _refusal(exc) from exc
    if is_family:
        command = started["command"]
        status_code = 201 if command["resolution"] == "started" and not command["replayed"] else 200
        return await _lifecycle_with_bundles(started, user_id=user_id, status_code=status_code)
    try:
        rendered = surface.subtest_start_payload(started)
        rendered["course_target"] = await _course_target(user_id, assessment)
        return _with_bundle(rendered, status_code=status.HTTP_201_CREATED)
    except text_catalog_service.TextCatalogError:
        raise _domain_error("assessment_result_unavailable", 409) from None


@router.post("/assessments/attempts/{attempt_id}/submit")
async def submit_attempt(
    attempt_id: str,
    payload: schemas.AssessmentAttemptSubmitRequest,
    current: AppEntryUser,
):
    assessment_lighting.refuse_until_lit()
    user_id = str(current["id"])
    attempt = await _attempt_for(user_id, attempt_id)
    attempt_id = str(attempt["id"])
    assessment = await _assessment_for_attempt(attempt)
    try:
        result = await assessment_attempt_service.submit(
            user_id=user_id, attempt_id=attempt_id, answers=payload.answers
        )
    except DiplomaRequirementsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail(), headers={"Cache-Control": "no-store"}) from None
    except assessment_attempt_service.AssessmentAttemptRefusedError as exc:
        raise _refusal(exc) from exc
    except attempts_repo.AttemptNotFoundError as exc:
        raise _domain_error(ATTEMPT_NOT_FOUND_DETAIL, 404) from exc
    if str(assessment["scope"]) == "family":
        return await _read_family_lifecycle(user_id, attempt_id)
    return await _result_with_bundles(result, assessment, user_id=user_id)


async def _read_family_lifecycle(user_id: str, attempt_id: str) -> JSONResponse:
    try:
        lifecycle = await assessment_attempt_service.read_lifecycle(user_id=user_id, attempt_id=attempt_id)
    except text_catalog_service.TextCatalogError:
        raise _domain_error("assessment_result_unavailable", 409) from None
    except DiplomaRequirementsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail(), headers={"Cache-Control": "no-store"}) from None
    except assessment_attempt_service.AssessmentAttemptRefusedError as exc:
        raise _refusal(exc) from exc
    except attempts_repo.AttemptNotFoundError as exc:
        raise _domain_error(ATTEMPT_NOT_FOUND_DETAIL, 404) from exc
    return await _lifecycle_with_bundles(lifecycle, user_id=user_id)


@router.post("/assessments/attempts/{attempt_id}/cancel")
async def cancel_attempt(attempt_id: str, payload: schemas.AssessmentAttemptCancelRequest, current: AppEntryUser):
    assessment_lighting.refuse_until_lit()
    user_id = str(current["id"])
    attempt = await _attempt_for(user_id, attempt_id)
    attempt_id = str(attempt["id"])
    assessment = await _assessment_for_attempt(attempt)
    if str(assessment["scope"]) != "family":
        raise _domain_error("attempt_scope_invalid", 409)
    try:
        lifecycle = await assessment_attempt_service.cancel(
            user_id=user_id, attempt_id=attempt_id, command_id=str(payload.command_id),
        )
    except DiplomaRequirementsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail(), headers={"Cache-Control": "no-store"}) from None
    except assessment_attempt_service.AssessmentAttemptRefusedError as exc:
        raise _refusal(exc) from exc
    except attempts_repo.AttemptNotFoundError as exc:
        raise _domain_error(ATTEMPT_NOT_FOUND_DETAIL, 404) from exc
    return await _lifecycle_with_bundles(lifecycle, user_id=user_id)


@router.get("/assessments/attempts/{attempt_id}")
async def read_attempt(attempt_id: str, current: AppEntryUser):
    assessment_lighting.refuse_until_lit()
    user_id = str(current["id"])
    attempt = await _attempt_for(user_id, attempt_id)
    attempt_id = str(attempt["id"])
    assessment = await _assessment_for_attempt(attempt)
    if str(assessment["scope"]) == "family":
        return await _read_family_lifecycle(user_id, attempt_id)
    try:
        result = await assessment_attempt_service.read_result(user_id=user_id, attempt_id=attempt_id)
    except DiplomaRequirementsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail(), headers={"Cache-Control": "no-store"}) from None
    except assessment_attempt_service.AssessmentAttemptRefusedError as exc:
        raise _refusal(exc) from exc
    except attempts_repo.AttemptNotFoundError as exc:
        raise _domain_error(ATTEMPT_NOT_FOUND_DETAIL, 404) from exc
    if result is None:
        raise _domain_error(ATTEMPT_NOT_SUBMITTED_CODE, 409)
    return await _result_with_bundles(result, assessment, user_id=user_id)


def _recovery_error(exc: Any) -> HTTPException:
    """A closed S05a refusal: the learner sees only the backend text, never a diagnosis."""
    text_id = {
        "qualification_recovery_not_applicable": "assessment.learner.diploma.recovery.not_applicable",
        "attempt_not_submitted": "assessment.learner.refused.attempt_not_submitted",
        "command_conflict": "assessment.learner.refused.command_conflict",
    }[exc.code]
    detail = presentation.compose_refusal(exc.code, text_id=text_id, facts={})
    return HTTPException(status_code=exc.status_code, detail=jsonable_encoder(detail), headers={"Cache-Control": "no-store"})


async def _recovery_target(user_id: str, attempt_id: str) -> tuple[dict[str, Any], str]:
    attempt = await _attempt_for(user_id, attempt_id)
    assessment = await _assessment_for_attempt(attempt)
    if str(assessment["scope"]) != "family":
        raise _domain_error("attempt_scope_invalid", 409)
    return attempt, str(assessment["course_family_id"])


@router.get("/assessments/attempts/{attempt_id}/qualification-recovery")
async def read_qualification_recovery(attempt_id: str, current: AppEntryUser):
    assessment_lighting.refuse_until_lit()
    user_id = str(current["id"])
    attempt, family_id = await _recovery_target(user_id, attempt_id)
    from ..db import pool
    from ..services import qualification_recovery_service

    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                payload = await qualification_recovery_service.read(
                    conn, subject_id=user_id, attempt=attempt, family_id=family_id)
    except qualification_recovery_service.QualificationRecoveryError as exc:
        raise _recovery_error(exc) from None
    except DiplomaRequirementsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail(), headers={"Cache-Control": "no-store"}) from None
    except DatabaseError:
        # Never log a driver diagnostic: it can contain an entire private tuple.
        return JSONResponse({"detail": "Service unavailable"}, status_code=503, headers={"Cache-Control": "no-store"})
    return JSONResponse(jsonable_encoder(payload), headers={"Cache-Control": "no-store"})


@router.post("/assessments/attempts/{attempt_id}/qualification-recovery")
async def request_qualification_recovery(
    attempt_id: str, payload: schemas.QualificationRecoveryRequest, current: AppEntryUser
):
    """C1-S05a-request: a durable E06 case for the own attempt; retry re-reads the same case."""
    assessment_lighting.refuse_until_lit()
    user_id = str(current["id"])
    attempt, family_id = await _recovery_target(user_id, attempt_id)
    from ..db import pool
    from ..services import qualification_recovery_service

    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                recovery = await qualification_recovery_service.request(
                    conn, subject_id=user_id, attempt=attempt, family_id=family_id, command_id=str(payload.command_id))
    except qualification_recovery_service.QualificationRecoveryError as exc:
        raise _recovery_error(exc) from None
    except DiplomaRequirementsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail(), headers={"Cache-Control": "no-store"}) from None
    except DatabaseError:
        # Never log a driver diagnostic: it can contain an entire private tuple.
        return JSONResponse({"detail": "Service unavailable"}, status_code=503, headers={"Cache-Control": "no-store"})
    return JSONResponse(jsonable_encoder(recovery), headers={"Cache-Control": "no-store"})
