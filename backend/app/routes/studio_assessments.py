
from __future__ import annotations

from typing import Any, Literal, Mapping
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from .. import schemas
from ..db import pool
from ..permissions import AdminEntryUser, TeacherEntryUser
from ..repositories import assessments as assessments_repo
from ..repositories import credentials as credentials_repo
from ..repositories import courses as courses_repo
from ..services import assessment_diploma_comparison_service as comparison
from ..services import assessment_lighting, studio_authority, text_catalog_service
from ..services import studio_assessment_presentation_service as presentation
from ..services import operator_assessment_service, studio_diploma_overview
from ..services.diploma_owner_authority import DiplomaOwnerAuthorityError
from .operator_assessment_completion import (
    OperatorVersionReviewRequest,
    ReviewCommandRequest,
    ReviewPublicationRequest,
    refused as operator_refused,
)

router = APIRouter(prefix="/studio", tags=["studio-assessments"])
operator_router = APIRouter(prefix="/operator", tags=["operator-assessments"])

NOT_FAMILY_OWNER_DETAIL = "Not course family owner"
FAMILY_NOT_FOUND_DETAIL = "Course family not found"
ASSESSMENT_NOT_FOUND_DETAIL = "assessment_not_found"
VERSION_NOT_FOUND_DETAIL = "version_not_found"
QUESTION_NOT_FOUND_DETAIL = "question_not_found"
RUN_NOT_FOUND_DETAIL = "generation_run_not_found"
COURSE_NOT_FOUND_DETAIL = "course_not_found"
PLACEMENT_IMMUTABLE_CODE = "placement_immutable"
NO_DRAFT_CODE = "no_draft"
# ACA02 §5.6–§5.9: the Studio amendment's refusal codes, each with a DCTA02 sentence.
FAMILY_NOT_ELIGIBLE_CODE = "family_not_diploma_eligible"
COURSE_NOT_STEP_CODE = "course_not_diploma_step"
PLACEMENT_INVALID_CODE = "placement_invalid"
DRAW_LOCKED_CODE = "draw_locked"
ASSESSMENT_PUBLISHED_CODE = "assessment_published"
ASSESSMENT_HAS_ATTEMPTS_CODE = "assessment_has_attempts"
GENERATION_IN_PROGRESS_CODE = "generation_in_progress"
NO_PUBLISHED_VERSION_CODE = "no_published_version"
SIGNATURE_LOCKED_CODE = "signature_locked"
FAMILY_ASSESSMENT_MISSING_CODE = "family_assessment_missing"


def _generation_service() -> Any:
    """T-C06's generation service, resolved at call time.

    A relative import rather than ``importlib`` with the dotted module name: the
    legacy-table quarantine (`test_legacy_app_services_quarantine.py`) forbids that
    literal token in route modules.
    """
    from ..services import assessment_generation_service

    return assessment_generation_service


def _studio_bundle(payload: Mapping[str, Any], *, status_code: int = 200) -> JSONResponse:
    body = text_catalog_service.attach_text_bundles(
        jsonable_encoder(payload),
        [text_catalog_service.ASSESSMENT_STUDIO_BUNDLE_ID, "practice.studio.v1"],
        text_catalog_service.DEFAULT_LOCALE,
    )
    return JSONResponse(body, status_code=status_code, headers={"Cache-Control": "no-store"})


def _operator_bundle(payload: Mapping[str, Any], *, status_code: int = 200) -> JSONResponse:
    body = text_catalog_service.attach_text_bundles(
        jsonable_encoder(payload),
        [text_catalog_service.ASSESSMENT_OPERATOR_BUNDLE_ID],
        text_catalog_service.DEFAULT_LOCALE,
    )
    return JSONResponse(body, status_code=status_code, headers={"Cache-Control": "no-store"})


def _conflict(code: str, *, operator: bool = False, bank: bool = False, **payload: Any) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            **jsonable_encoder(payload),
            **presentation.refusal(code, facts=jsonable_encoder(payload), operator=operator, bank=bank),
        },
    )


def _not_found(code: str, *, operator: bool = False) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=presentation.refusal(code, operator=operator))


async def _course_for_teacher_or_404(course_id: str, teacher_id: str) -> dict[str, Any]:
    try:
        return await studio_authority.get_course_for_teacher_or_404(course_id, teacher_id)
    except HTTPException as exc:
        if exc.status_code not in {403, 404} or not isinstance(exc.detail, str):
            raise
        raise HTTPException(status_code=exc.status_code, detail=presentation.refusal(exc.detail)) from exc


async def _family_for_teacher_or_404(
    course_family_id: str, teacher_id: str, *, conn: Any | None = None
) -> dict[str, Any]:
    family = await assessments_repo.get_course_family(course_family_id=course_family_id, conn=conn)
    if family is None:
        raise _not_found(FAMILY_NOT_FOUND_DETAIL)
    if str(family.get("teacher_id") or "") != teacher_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=presentation.refusal(NOT_FAMILY_OWNER_DETAIL))
    return family


async def _assessment_for_teacher_or_404(assessment_id: str, teacher_id: str) -> dict[str, Any]:
    assessment = await assessments_repo.get_assessment(assessment_id=assessment_id)
    if assessment is None:
        raise _not_found(ASSESSMENT_NOT_FOUND_DETAIL)
    await _family_for_teacher_or_404(str(assessment["course_family_id"]), teacher_id)
    return assessment


async def _draft_or_409(assessment_id: str) -> dict[str, Any]:
    draft = await assessments_repo.get_draft_version(assessment_id=assessment_id)
    if draft is None:
        raise _conflict(NO_DRAFT_CODE, assessment_id=assessment_id)
    return draft


async def _question_for_teacher_or_404(question_id: str, teacher_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """(question, its version) after the ownership check through the version's placement."""
    question = await assessments_repo.get_question(question_id=question_id)
    if question is None:
        raise _not_found(QUESTION_NOT_FOUND_DETAIL)
    version = await assessments_repo.get_version(version_id=str(question["version_id"]))
    if version is None:
        raise _not_found(QUESTION_NOT_FOUND_DETAIL)
    await _assessment_for_teacher_or_404(str(version["assessment_id"]), teacher_id)
    return question, version


def _map_repo_error(exc: RuntimeError, *, operator: bool = False, bank: bool = False) -> HTTPException:
    if isinstance(exc, comparison.DiplomaDuplicateSubtestError):
        return _conflict(exc.code, operator=operator, bank=bank, question_ids=list(exc.question_ids))
    if isinstance(exc, comparison.ComparisonChangedError):
        return _conflict(exc.code, operator=operator, bank=bank)
    if isinstance(exc, DiplomaOwnerAuthorityError):
        return HTTPException(status_code=403, detail=operator_assessment_service.refusal_detail(
            operator_assessment_service.OperatorAssessmentRefused("access_denied", status_code=403)))
    if isinstance(exc, assessments_repo.AssessmentQuestionInvalidError):
        facts = {key: value for key, value in {"field": exc.field, "reason": exc.reason}.items() if value is not None}
        return _conflict("question_invalid", operator=operator, **facts)
    if isinstance(exc, assessments_repo.AssessmentPublicationRefusedError):
        code = exc.reasons[0] if len(exc.reasons) == 1 else "publication_refused"
        return _conflict(code, operator=operator, reasons=exc.reasons)
    if isinstance(exc, assessments_repo.AssessmentDrawLockedError):
        # The reason is a fact the client shows beside the locked draw (ACA02 §5.6).
        return _conflict(DRAW_LOCKED_CODE, operator=operator, reason=exc.reason)
    mapping = {
        assessments_repo.AssessmentDrawOutOfLawError: "draw_out_of_law",
        assessments_repo.AssessmentPlacementConflictError: "placement_conflict",
        assessments_repo.AssessmentInvalidPlacementError: PLACEMENT_INVALID_CODE,
        assessments_repo.AssessmentTitleBlankError: "title_blank",
        assessments_repo.AssessmentVersionFrozenError: "version_frozen",
        assessments_repo.AssessmentDraftExistsError: "draft_exists",
        assessments_repo.AssessmentQuestionPositionConflictError: "question_position_conflict",
        assessments_repo.AssessmentQuestionCreationConflictError: "question_creation_conflict",
        assessments_repo.AssessmentQuestionSaveUnavailableError: "question_save_unavailable",
        assessments_repo.AssessmentQuestionChangedError: "question_changed",
        assessments_repo.AssessmentQuestionInvalidError: "question_invalid",
        assessments_repo.AssessmentPublishedError: ASSESSMENT_PUBLISHED_CODE,
        assessments_repo.AssessmentHasAttemptsError: ASSESSMENT_HAS_ATTEMPTS_CODE,
        assessments_repo.AssessmentNoPublishedVersionError: NO_PUBLISHED_VERSION_CODE,
    }
    for error_type, code in mapping.items():
        if isinstance(exc, error_type):
            return _conflict(code, operator=operator)
    if isinstance(exc, assessments_repo.AssessmentQuestionNotFoundError):
        return _not_found(QUESTION_NOT_FOUND_DETAIL, operator=operator)
    if isinstance(exc, assessments_repo.AssessmentVersionNotFoundError):
        return _not_found(VERSION_NOT_FOUND_DETAIL, operator=operator)
    if isinstance(exc, assessments_repo.AssessmentNotFoundError):
        return _not_found(ASSESSMENT_NOT_FOUND_DETAIL, operator=operator)
    raise exc


async def _bank_with_keys(version_id: str) -> list[dict[str, Any]]:
    """The draft bank for the teacher only: the questions with their keys (ACS01 §2)."""
    questions = await assessments_repo.list_version_questions(version_id=version_id)
    keys = await assessments_repo.get_answer_keys(question_ids=[str(q["id"]) for q in questions])
    return [{**q, "correct": keys.get(str(q["id"]))} for q in questions]


async def _course_assessment_rows(course_id: str) -> list[dict[str, Any]]:
    return [await presentation.placement_row(assessment)
            for assessment in await assessments_repo.list_course_assessments(course_id=course_id)]


async def _refuse_while_family_run_is_active(course_family_id: str) -> None:
    """ASMT01 Law 19b: a deletion or a new version waits for the family's active run, after
    the stale release every request that meets the family's runs applies."""
    await assessments_repo.release_stale_family_runs(course_family_id=course_family_id)
    active = await assessments_repo.active_family_generation_run(course_family_id=course_family_id)
    if active is not None:
        raise _conflict(GENERATION_IN_PROGRESS_CODE, run_id=str(active["id"]), kurs=str(active["course_title"]))


# ------------------------------------------------------------------ teacher


@router.get("/course-families/{family_id}/diploma-overview")
async def diploma_overview(family_id: UUID, current: TeacherEntryUser):
    assessment_lighting.refuse_until_lit(surface="studio")

    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute("set transaction isolation level repeatable read, read only")
            family = await _family_for_teacher_or_404(str(family_id), str(current["id"]), conn=conn)
            result = await studio_diploma_overview.compose(str(family_id), family["name"], conn)
    return _studio_bundle(result)


@router.get("/courses/{course_id}/assessments")
async def list_studio_course_assessments(course_id: str, current: TeacherEntryUser):
    """The course's assessments and the family facts of ACA02 §5.2.

    The family editor uses the canonical last course to load the family's assessment.
    Step editors use the same course facts and the link to the education overview. Every field added by
    ACA02 is optional for the client.
    """
    assessment_lighting.refuse_until_lit(surface="studio")
    course = await _course_for_teacher_or_404(course_id, str(current["id"]))
    family_id = str(course.get("course_group_id") or "")
    facts = await assessments_repo.family_facts(course_id=course_id)
    family_test = facts["diploma_assessment"]
    # Law 19b: the read releases a stale run first; the run facts and the share below are
    # computed after the release (ACA02 §5.2).
    generation = await _generation_service().describe_course_generation(
        course_id=course_id, course_family_id=family_id or None
    )
    definition = await credentials_repo.get_definition(course_family_id=family_id) if family_id else None
    signature_locked = (
        await credentials_repo.family_has_credentials(course_family_id=family_id) if definition is not None else None
    )
    payload: dict[str, Any] = {
        "course_id": course_id,
        "course_family_id": family_id or None,
        "assessments": await _course_assessment_rows(course_id),
        "family": presentation.family_presentation(facts, generation_share=generation.get("family_share")),
        "family_assessment": None,
        "family_share": None,
        # The missing family draft can be prepared from any premium step. The
        # full diploma editor and the learner placement remain at the last course.
        "diploma_draw_options": presentation.diploma_draw_options()
        if facts["is_last_course"] or (facts["is_step"] and facts["diploma_eligible"] and family_test is None)
        else None,
        "generation": {
            **generation,
            "active_run": presentation.generation_presentation(generation["active_run"])
            if generation["active_run"]
            else None,
            "latest_run": presentation.generation_presentation(generation["latest_run"])
            if generation["latest_run"]
            else None,
            "presentation": presentation.generation_gate_presentation(generation),
        },
        "credential_definition": presentation.definition_presentation(definition, signature_locked=signature_locked),
        "lesson_options": presentation.lesson_options(await courses_repo.list_studio_course_lessons(course_id)),
    }
    if family_test is not None and facts["is_last_course"]:
        payload["family_assessment"] = await presentation.placement_row(family_test, actor_user_id=str(current["id"]))
        payload["review_notices"] = payload["family_assessment"].get("review_notices", [])
    if family_test is not None and facts["is_step"]:
        share = await assessments_repo.count_family_share(
            family_assessment_id=str(family_test["id"]), course_id=course_id
        )
        payload["family_share"] = presentation.family_share_presentation(share, quota=share["quota"])
    displayed_rows = [*payload["assessments"]]
    if payload["family_assessment"] is not None:
        displayed_rows.append(payload["family_assessment"])
    payload["presentation"] = presentation.course_presentation(displayed_rows)
    return _studio_bundle(payload)


@router.post("/courses/{course_id}/assessment-generation-runs", status_code=status.HTTP_202_ACCEPTED)
async def request_generation_run(course_id: str, current: TeacherEntryUser):
    assessment_lighting.refuse_until_lit(surface="studio")
    teacher_id = str(current["id"])
    course = await _course_for_teacher_or_404(course_id, teacher_id)
    family_id = str(course.get("course_group_id") or "")
    if family_id:
        await _family_for_teacher_or_404(family_id, teacher_id)
    generation = _generation_service()
    try:
        run = await generation.request_run(course_id=course_id, requested_by=teacher_id)
    except generation.AssessmentGenerationError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=presentation.refusal(
                exc.code, generation=True, facts={"question_ids": list(exc.question_ids)} if exc.question_ids else {}
            ),
        ) from exc
    # Described like the read is, so the status sentence carries the derived draft count and
    # the progress (ACA02 §5.4), also for the row returned as reused.
    described = await generation.describe_run(run)
    return _studio_bundle(
        presentation.generation_presentation({**described, "run_id": str(run["id"])}),
        status_code=status.HTTP_202_ACCEPTED,
    )


@router.get("/assessment-generation-runs/{run_id}")
async def read_generation_run(run_id: str, current: TeacherEntryUser):
    """The run's state (ACA02 §5.4): the read releases a stale run first (Law 19b), so a hung
    run is shown as released also to the one who only polls."""
    assessment_lighting.refuse_until_lit(surface="studio")
    run = await assessments_repo.get_generation_run(run_id=run_id)
    if run is None:
        raise _not_found(RUN_NOT_FOUND_DETAIL)
    await _course_for_teacher_or_404(str(run["course_id"]), str(current["id"]))
    generation = _generation_service()
    if await generation.release_stale_runs_of_course(str(run["course_id"])):
        run = await assessments_repo.get_generation_run(run_id=run_id) or run
    described = await generation.describe_run(run)
    return _studio_bundle(presentation.generation_presentation(described))


@router.put("/assessments/{assessment_id}")
async def put_assessment(assessment_id: str, payload: schemas.StudioAssessmentPut, current: TeacherEntryUser):
    """Creates the placement under the given id, or edits its title, draw size and status.

    The placement itself (scope, course, lesson) is fixed at creation: a version pins its
    world (ASMT01 Law 8), so a placement that must move is retired and a new one is made.
    """
    assessment_lighting.refuse_until_lit(surface="studio")
    teacher_id = str(current["id"])
    existing = await assessments_repo.get_assessment(assessment_id=assessment_id)
    if existing is None:
        if payload.scope == "family":
            family_id = str(payload.course_family_id or "")
            if not family_id:
                raise _conflict(PLACEMENT_INVALID_CODE)
            await _family_for_teacher_or_404(family_id, teacher_id)
            # ASMT01 §3 *Diploma-eligible family* as amended (ACA02 §4.1): two public steps.
            eligibility = await assessments_repo.family_eligibility(course_family_id=family_id)
            if not eligibility["eligible"]:
                raise _conflict(FAMILY_NOT_ELIGIBLE_CODE, step_count=len(eligibility["courses"]))
        else:
            course = await _course_for_teacher_or_404(str(payload.course_id or ""), teacher_id)
            family_id = str(course.get("course_group_id") or "")
            if not family_id:
                raise _conflict(PLACEMENT_INVALID_CODE)
            if payload.scope == "course":
                # A course assessment belongs to a public premium course, including courses outside a diploma track.
                facts = await assessments_repo.family_facts(course_id=str(payload.course_id))
                if not facts["is_step"]:
                    raise _conflict(COURSE_NOT_STEP_CODE)
        try:
            # Placement and first draft in one transaction; a family placement is bound to an
            # existing unbound credential definition in the same transaction (ACA02 §5.6).
            await assessments_repo.create_placement_with_draft(
                course_family_id=family_id,
                scope=payload.scope,
                course_id=str(payload.course_id) if payload.course_id else None,
                lesson_id=str(payload.lesson_id) if payload.lesson_id else None,
                title=payload.title,
                served_question_count=payload.served_question_count,
                author_user_id=teacher_id,
                assessment_id=assessment_id,
            )
        except RuntimeError as exc:
            raise _map_repo_error(exc) from exc
        return _studio_bundle(
            {
                "assessment": await assessments_repo.get_assessment(assessment_id=assessment_id),
                "created": True,
                "presentation": presentation.command_status("assessment.studio.placement.saved"),
            },
            status_code=status.HTTP_201_CREATED,
        )

    await _family_for_teacher_or_404(str(existing["course_family_id"]), teacher_id)
    same_placement = (
        str(existing["scope"]) == payload.scope
        and str(existing.get("course_id") or "") == str(payload.course_id or "")
        and str(existing.get("lesson_id") or "") == str(payload.lesson_id or "")
    )
    if not same_placement:
        raise _conflict(PLACEMENT_IMMUTABLE_CODE, assessment_id=assessment_id)
    try:
        updated = await assessments_repo.update_assessment(
            assessment_id=assessment_id,
            title=payload.title,
            served_question_count=payload.served_question_count,
        )
        if payload.status == "retired" and str(updated.get("status")) != "retired":
            updated = await assessments_repo.retire_assessment(assessment_id=assessment_id)
    except RuntimeError as exc:
        raise _map_repo_error(exc) from exc
    return _studio_bundle({"assessment": updated, "created": False,
                           "presentation": presentation.command_status("assessment.studio.placement.saved")})


@router.get("/assessments/{assessment_id}/draft/questions")
async def read_draft_questions(
    assessment_id: str, current: TeacherEntryUser, course_id: str | None = None,
    response_mode: Literal["bank", "authoring"] = "bank",
):
    """The draft bank with its keys for the teacher; with ``course_id`` only the questions whose
    source lesson lies in that course of the family, the review header counting that selection
    (ACS01 §2 as amended by ACA02 §5.5). A course outside the family is not found."""
    assessment_lighting.refuse_until_lit(surface="studio")
    if response_mode == "authoring":
        return _studio_bundle(await _question_authoring_state(assessment_id, str(current["id"])))
    assessment = await _assessment_for_teacher_or_404(assessment_id, str(current["id"]))
    draft = await _draft_or_409(assessment_id)
    bank = await _bank_with_keys(str(draft["id"]))
    if not course_id:
        return _studio_bundle(
            await presentation.draft_payload(
                assessment=assessment, draft=draft, questions=bank, actor_user_id=str(current["id"])
            )
        )
    try:
        UUID(course_id)
    except ValueError:
        raise _not_found(COURSE_NOT_FOUND_DETAIL) from None
    course = await assessments_repo.get_course_family_of_course(course_id=course_id)
    if course is None or str(course.get("course_group_id") or "") != str(assessment["course_family_id"]):
        raise _not_found(COURSE_NOT_FOUND_DETAIL)
    in_course = {str(q["id"]) for q in await assessments_repo.list_draft_questions_for_course(
        version_id=str(draft["id"]), course_id=course_id)}
    return _studio_bundle(
        await presentation.draft_payload(
            assessment=assessment,
            draft=draft,
            questions=[q for q in bank if str(q["id"]) in in_course],
            bank_questions=bank,
            actor_user_id=str(current["id"]),
        )
    )


def _question_editor_payload(question: dict[str, Any], correct: Any) -> dict[str, Any]:
    return presentation.question_presentation({
        **question, "correct": correct,
        "editor_revision": assessments_repo.question_editor_revision(question, correct),
    }, {})


async def _question_authoring_state(assessment_id: str, teacher_id: str) -> dict[str, Any]:
    """A consistent whole-bank editor read, without publication/readiness work."""
    from ..repositories import assessment_reviews

    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute("set transaction isolation level repeatable read, read only")
            assessment = await assessments_repo.get_assessment(assessment_id=assessment_id, conn=conn)
            if assessment is None:
                raise _not_found(ASSESSMENT_NOT_FOUND_DETAIL)
            await _family_for_teacher_or_404(str(assessment["course_family_id"]), teacher_id, conn=conn)
            draft = await assessments_repo.get_draft_version(assessment_id=assessment_id, conn=conn)
            if draft is None:
                raise _conflict(NO_DRAFT_CODE, assessment_id=assessment_id)
            rows = await assessments_repo.list_version_questions(version_id=str(draft["id"]), conn=conn)
            keys = await assessments_repo.get_answer_keys(question_ids=[str(q["id"]) for q in rows], conn=conn)
            head = await assessment_reviews.head(version_id=str(draft["id"]), conn=conn)
            editable = not (
                assessment.get("status") == "retired" or draft.get("retired_at") or draft.get("published_at")
                or (head is not None and head["state"] in {"requested", "approved", "published"})
            )
            return {
                "assessment_id": str(assessment["id"]),
                "version": {"id": str(draft["id"]), "version": int(draft["version"])},
                "questions": [_question_editor_payload(q, keys.get(str(q["id"])))
                              for q in rows],
                "editable": editable,
            }


@router.put("/assessments/{assessment_id}/draft/questions")
async def put_draft_questions(
    assessment_id: str, payload: schemas.StudioDraftQuestionsPut, current: TeacherEntryUser,
    response_mode: Literal["bank", "saved_questions"] = "bank",
):
    """Edits questions of the draft bank: with an id an edit (Law 15), without one a new question."""
    assessment_lighting.refuse_until_lit(surface="studio")
    teacher_id = str(current["id"])
    assessment = await _assessment_for_teacher_or_404(assessment_id, teacher_id)
    draft = await _draft_or_409(assessment_id)
    if payload.expected_version_id is not None and str(payload.expected_version_id) != str(draft["id"]):
        raise _conflict("draft_changed")
    try:
        saved = await assessments_repo.upsert_draft_questions(version_id=str(draft["id"]), questions=[{
            "question_id": str(item.id) if item.id else None, "position": item.position,
            "creation_id": str(item.creation_id) if item.creation_id else None,
            "kind": item.kind, "prompt": item.prompt, "options": item.options,
            "explanation": item.explanation, "source_block_ref": item.source_block_ref,
            "authored_by_authority": "teacher", "source": item.source or {"authored_by": teacher_id},
            "correct": item.correct,
        } for item in payload.questions])
    except RuntimeError as exc:
        raise _map_repo_error(exc, bank=True) from exc
    if response_mode == "saved_questions":
        return _studio_bundle({
            "assessment_id": str(assessment["id"]),
            "version": {"id": str(draft["id"]), "version": int(draft["version"])},
            "questions": [_question_editor_payload(row, item.correct)
                          for row, item in zip(saved, payload.questions, strict=True)],
            "presentation": presentation.command_status("assessment.studio.question.saved"),
        })
    result = await presentation.draft_payload(
        assessment=assessment, draft=draft, questions=await _bank_with_keys(str(draft["id"]))
    )
    result["presentation"].update(presentation.command_status("assessment.studio.question.saved"))
    return _studio_bundle(result)


@router.put("/assessments/{assessment_id}/draft/questions/{question_id}")
async def edit_draft_question(
    assessment_id: str, question_id: str, payload: schemas.StudioQuestionEdit, current: TeacherEntryUser
):
    assessment_lighting.refuse_until_lit(surface="studio")
    teacher_id = str(current["id"])
    question, version = await _question_for_teacher_or_404(question_id, teacher_id)
    if str(version["assessment_id"]) != assessment_id:
        raise _not_found(QUESTION_NOT_FOUND_DETAIL)
    try:
        edited = await assessments_repo.upsert_draft_question(
            version_id=str(version["id"]),
            question_id=question_id,
            position=payload.position if payload.position is not None else int(question["position"]),
            kind=payload.kind,
            prompt=payload.prompt,
            options=payload.options,
            explanation=payload.explanation,
            source_block_ref=payload.source_block_ref,
            authored_by_authority="teacher",
            source=payload.source or question.get("source") or {"authored_by": teacher_id},
            correct=payload.correct,
            expected_revision=payload.expected_revision,
        )
    except RuntimeError as exc:
        raise _map_repo_error(exc) from exc
    result = _question_editor_payload(edited, payload.correct)
    result.setdefault("presentation", {}).update(presentation.command_status("assessment.studio.question.saved"))
    return _studio_bundle(result)


@router.post("/assessments/{assessment_id}/draft/questions/{question_id}/approve")
async def approve_draft_question(assessment_id: str, question_id: str, current: TeacherEntryUser):
    assessment_lighting.refuse_until_lit(surface="studio")
    teacher_id = str(current["id"])
    _question, version = await _question_for_teacher_or_404(question_id, teacher_id)
    if str(version["assessment_id"]) != assessment_id:
        raise _not_found(QUESTION_NOT_FOUND_DETAIL)
    try:
        approved = await assessments_repo.approve_question(question_id=question_id, approved_by=teacher_id)
    except RuntimeError as exc:
        raise _map_repo_error(exc) from exc
    assessment = await _assessment_for_teacher_or_404(assessment_id, teacher_id)
    keys = await assessments_repo.get_answer_keys(question_ids=[question_id])
    result = await presentation.question_with_comparison(
        assessment=assessment,
        question={**approved, "correct": keys.get(question_id)},
        lessons=await presentation.authorized_lessons(assessment),
    )
    result.setdefault("presentation", {}).update(presentation.command_status("assessment.studio.title.approved"))
    return _studio_bundle(result)


@router.post(
    "/assessments/{assessment_id}/draft/questions/{question_id}/reject", status_code=status.HTTP_204_NO_CONTENT
)
async def reject_draft_question(assessment_id: str, question_id: str, current: TeacherEntryUser):
    assessment_lighting.refuse_until_lit(surface="studio")
    _question, version = await _question_for_teacher_or_404(question_id, str(current["id"]))
    if str(version["assessment_id"]) != assessment_id:
        raise _not_found(QUESTION_NOT_FOUND_DETAIL)
    try:
        await assessments_repo.delete_draft_question(question_id=question_id)
    except RuntimeError as exc:
        raise _map_repo_error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/assessments/{assessment_id}/draft/questions/{question_id}/regenerate")
async def regenerate_draft_question(assessment_id: str, question_id: str, current: TeacherEntryUser):
    assessment_lighting.refuse_until_lit(surface="studio")
    _question, version = await _question_for_teacher_or_404(question_id, str(current["id"]))
    if str(version["assessment_id"]) != assessment_id:
        raise _not_found(QUESTION_NOT_FOUND_DETAIL)
    generation = _generation_service()
    try:
        regenerated = await generation.regenerate_question(
            question_id=question_id, requested_by=str(current["id"])
        )
    except generation.AssessmentGenerationError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=presentation.refusal(
                exc.code, generation=True, facts={"question_ids": list(exc.question_ids)} if exc.question_ids else {}
            ),
        ) from exc
    assessment = await _assessment_for_teacher_or_404(assessment_id, str(current["id"]))
    result = await presentation.question_with_comparison(
        assessment=assessment, question=regenerated, lessons=await presentation.authorized_lessons(assessment)
    )
    result.setdefault("presentation", {}).update(presentation.command_status("assessment.studio.question.saved"))
    return _studio_bundle(result)


@router.post("/assessments/{assessment_id}/publish")
async def publish_assessment(
    assessment_id: str, current: TeacherEntryUser, payload: ReviewPublicationRequest | None = None
):
    assessment_lighting.refuse_until_lit(surface="studio")
    teacher_id = str(current["id"])
    assessment = await _assessment_for_teacher_or_404(assessment_id, teacher_id)
    from ..services import assessment_review_service as review
    try:
        if assessment["scope"] == "family":
            if payload is None:
                reasons = await assessments_repo.publication_refusals(assessment_id=assessment_id)
                raise assessments_repo.AssessmentPublicationRefusedError([*reasons, "review_request_missing"])
            result = await review.command(
                action="published",
                assessment_id=assessment_id,
                actor_user_id=teacher_id,
                submission_id=str(payload.submission_id),
                command_id=str(payload.command_id),
                expected_review_revision=payload.expected_review_revision,
            )
            return _studio_bundle(result, status_code=200 if result.get("replayed") else 201)
        published = await assessments_repo.publish_version(assessment_id=assessment_id, published_by=teacher_id)
    except assessments_repo.AssessmentPublicationRefusedError as exc:
        draft = await assessments_repo.get_draft_version(assessment_id=assessment_id)
        questions = await assessments_repo.list_version_questions(version_id=str(draft["id"])) if draft else []
        lessons = await presentation.authorized_lessons(assessment)
        empty_ids = (
            await assessments_repo.list_empty_lessons(lesson_ids=list(lessons)) if "empty_lesson" in exc.reasons else []
        )
        details = presentation.publication_details(
            assessment=assessment,
            questions=questions,
            reasons=list(exc.reasons),
            lessons=lessons,
            empty_lesson_ids=empty_ids,
            missing_subtest_courses=await presentation.missing_subtest_courses(assessment, list(exc.reasons)),
            family_allocation=await presentation.allocation_for_refusals(
                assessment, list(exc.reasons), version=draft, questions=questions
            ),
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                **presentation.refusal("publication_refused", facts={"reasons": list(exc.reasons)}),
                "reasons": list(exc.reasons),
                "publication_refusal_details": details,
            },
            headers={"Cache-Control": "no-store"},
        ) from exc
    except review.ReviewRefused as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=presentation.refusal(
                exc.code, bank=True, facts={"reasons": exc.reasons, "question_ids": list(exc.question_ids)}
            ),
            headers={"Cache-Control": "no-store"},
        ) from exc
    except (comparison.DiplomaDuplicateSubtestError, comparison.ComparisonChangedError) as exc:
        raise _map_repo_error(exc, bank=True) from exc
    # "Publicerad" is already catalog-owned; no operator bundle is exposed.
    return _studio_bundle(
        {"version": published, "presentation": presentation.command_status("assessment.operator.version.published")},
        status_code=status.HTTP_201_CREATED,
    )


@router.post("/assessments/{assessment_id}/draft/review-submissions")
async def request_review(assessment_id: UUID, payload: ReviewCommandRequest, current: TeacherEntryUser):
    from ..services import assessment_review_service as review
    assessment_lighting.refuse_until_lit(surface="studio")
    try:
        result = await review.command(
            action="requested",
            assessment_id=str(assessment_id),
            actor_user_id=str(current["id"]),
            command_id=str(payload.command_id),
            expected_review_revision=payload.expected_review_revision,
        )
        return _studio_bundle(result, status_code=201 if result["created"] else 200)
    except review.ReviewRefused as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=presentation.refusal(
                exc.code, bank=True, facts={"reasons": exc.reasons, "question_ids": list(exc.question_ids)}
            ),
            headers={"Cache-Control": "no-store"},
        ) from exc


@router.post("/assessments/{assessment_id}/review-submissions/{submission_id}/withdraw")
async def withdraw_review(
    assessment_id: UUID, submission_id: UUID, payload: ReviewCommandRequest, current: TeacherEntryUser
):
    from ..services import assessment_review_service as review

    assessment_lighting.refuse_until_lit(surface="studio")
    try:
        return _studio_bundle(
            await review.command(
                action="withdrawn",
                assessment_id=str(assessment_id),
                submission_id=str(submission_id),
                actor_user_id=str(current["id"]),
                command_id=str(payload.command_id),
                expected_review_revision=payload.expected_review_revision,
            )
        )
    except review.ReviewRefused as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=presentation.refusal(
                exc.code, bank=True, facts={"reasons": exc.reasons, "question_ids": list(exc.question_ids)}
            ),
            headers={"Cache-Control": "no-store"},
        ) from exc


async def _account_examiner_name(conn, *, family_id: str, teacher_id: str) -> str:
    definition = await credentials_repo.get_definition(course_family_id=family_id, conn=conn)
    if definition is not None and str(definition["examiner_user_id"]) == teacher_id:
        name = str(definition["examiner_signature_name"] or "").strip()
        if name:
            return name
    async with conn.cursor() as cur:
        await cur.execute("select display_name from app.profiles where user_id=%s::uuid for share", (teacher_id,))
        row = await cur.fetchone()
    name = str(row[0] or "").strip() if row else ""
    if not name:
        raise _conflict("examiner_name_missing")
    return name


@router.put("/course-families/{family_id}/credential-definition")
async def put_credential_definition(
    family_id: str, payload: schemas.StudioCredentialDefinitionPut, current: TeacherEntryUser
):
    assessment_lighting.refuse_until_lit(surface="studio")
    teacher_id = str(current["id"])
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                await credentials_repo.lock_definition_scope(
                    course_family_id=family_id, subject_ids=[teacher_id], conn=conn,
                )
                await _family_for_teacher_or_404(family_id, teacher_id, conn=conn)
                signature_name = await _account_examiner_name(conn, family_id=family_id, teacher_id=teacher_id)
                family_test = await assessments_repo.get_family_assessment(course_family_id=family_id, conn=conn)
                definition = await credentials_repo.upsert_definition(
                    course_family_id=family_id,
                    title=payload.title,
                    examiner_user_id=teacher_id,
                    examiner_signature_name=signature_name,
                    quality_assurance_confirmed=payload.quality_assurance_confirmed,
                    confirmed_by=teacher_id,
                    family_assessment_id=str(family_test["id"]) if family_test else None,
                    actor_user_id=teacher_id,
                    conn=conn,
                )
                signature_locked = await credentials_repo.family_has_credentials(course_family_id=family_id, conn=conn)
    except credentials_repo.SignatureLockedError as exc:
        raise _conflict(SIGNATURE_LOCKED_CODE) from exc
    except credentials_repo.DefinitionAuthorityError as exc:
        if exc.reason == "family_not_found":
            raise _not_found(FAMILY_NOT_FOUND_DETAIL) from exc
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail=presentation.refusal(NOT_FAMILY_OWNER_DETAIL)) from exc
    except assessments_repo.AssessmentPublicationRefusedError as exc:
        raise _map_repo_error(exc) from exc
    title_status = "title.approved" if definition.get("title_status") == "approved" else "title.saved"
    return _studio_bundle(
        {
            "definition": presentation.definition_presentation(definition, signature_locked=signature_locked),
            "presentation": presentation.command_status("assessment.studio." + title_status),
        }
    )


@router.get("/course-families/{family_id}/credential-results")
async def read_credential_results(family_id: str, current: TeacherEntryUser):
    assessment_lighting.refuse_until_lit(surface="studio")
    await _family_for_teacher_or_404(family_id, str(current["id"]))
    results = await assessments_repo.family_results(course_family_id=family_id)
    return _studio_bundle({"course_family_id": family_id, **results})




@router.post("/courses/{course_id}/assessment-step", status_code=status.HTTP_202_ACCEPTED)
async def create_assessment_step(
    course_id: str, current: TeacherEntryUser, payload: schemas.StudioAssessmentStepPost | None = None
):
    assessment_lighting.refuse_until_lit(surface="studio")
    teacher_id = str(current["id"])
    course = await _course_for_teacher_or_404(course_id, teacher_id)
    family_id = str(course.get("course_group_id") or "")
    if not family_id:
        raise _conflict(PLACEMENT_INVALID_CODE)
    await _family_for_teacher_or_404(family_id, teacher_id)
    facts = await assessments_repo.family_facts(course_id=course_id)
    if not facts["is_step"]:
        raise _conflict(COURSE_NOT_STEP_CODE)
    if facts["diploma_eligible"] and facts["diploma_assessment"] is None:
        raise _conflict(FAMILY_ASSESSMENT_MISSING_CODE, last_course=facts["last_course"])
    generation = _generation_service()
    try:
        result = await generation.request_step_run(
            course_id=course_id, course_family_id=family_id, requested_by=teacher_id,
            title=presentation.render_text("assessment.studio.placement.scope.course"),
            assessment_id=str(payload.assessment_id) if payload and payload.assessment_id else None,
        )
    except generation.AssessmentGenerationError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=presentation.refusal(
                exc.code, generation=True, facts={"question_ids": list(exc.question_ids)} if exc.question_ids else {}
            ),
        ) from exc
    except RuntimeError as exc:
        raise _map_repo_error(exc) from exc
    run = result["run"]
    described = presentation.generation_presentation({**(await generation.describe_run(run)), "run_id": str(run["id"])})
    return _studio_bundle({
        "assessment": result["assessment"], "created": result["created"],
        "run_id": str(run["id"]), "status": described["status"], "reused": bool(run.get("reused")),
        "run": described, "presentation": described["presentation"],
    }, status_code=status.HTTP_202_ACCEPTED)


@router.delete("/assessments/{assessment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_assessment(assessment_id: str, current: TeacherEntryUser):
    assessment_lighting.refuse_until_lit(surface="studio")
    assessment = await _assessment_for_teacher_or_404(assessment_id, str(current["id"]))
    await _refuse_while_family_run_is_active(str(assessment["course_family_id"]))
    try:
        await assessments_repo.delete_unpublished_assessment(assessment_id=assessment_id)
    except RuntimeError as exc:
        raise _map_repo_error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/assessments/{assessment_id}/versions", status_code=status.HTTP_201_CREATED)
async def open_next_version(assessment_id: str, current: TeacherEntryUser):
    """The next draft version as a copy of the latest published bank, every question
    unapproved, questions of retired lessons left out (ASMT01 Law 15 as amended by ACA02
    §4.6); refuses `draft_exists`, `no_published_version` and `generation_in_progress`."""
    assessment_lighting.refuse_until_lit(surface="studio")
    assessment = await _assessment_for_teacher_or_404(assessment_id, str(current["id"]))
    await _refuse_while_family_run_is_active(str(assessment["course_family_id"]))
    try:
        draft, _copied = await assessments_repo.copy_published_bank_to_draft(assessment_id=assessment_id)
    except RuntimeError as exc:
        raise _map_repo_error(exc, bank=True) from exc
    result = await presentation.draft_payload(
        assessment=assessment, draft=draft, questions=await _bank_with_keys(str(draft["id"]))
    )
    result["presentation"].update(
        presentation.command_status("assessment.studio.version.created", n=int(draft["version"]))
    )
    return _studio_bundle(result, status_code=status.HTTP_201_CREATED)


# ----------------------------------------------------------------- operator


async def _aveli_bank_payload(version: int, *, conn: Any | None = None) -> dict[str, Any]:
    questions = await assessments_repo.list_aveli_version_questions(version=version, conn=conn)
    keys = await assessments_repo.get_aveli_answer_keys(question_ids=[str(q["id"]) for q in questions], conn=conn)
    return {
        "draft_version": version,
        "questions": [{**q, "correct": keys.get(str(q["id"]))} for q in questions],
        "versions": await assessments_repo.list_aveli_versions(conn=conn),
        "published": await assessments_repo.list_published_aveli_conduct_questions(conn=conn),
        "presentation": presentation.operator_bank_presentation(version, len(questions)),
    }


@operator_router.get("/assessments/aveli-quality-assurance/draft/questions")
async def read_aveli_draft_questions(current: AdminEntryUser):
    """Aveli's quality-assurance bank, with its keys for the operator only (ASMT01 Law 9, Law 18)."""
    assessment_lighting.refuse_until_lit(surface="operator")
    del current
    async with assessments_repo.pool.connection() as conn:
        version = await assessments_repo.aveli_draft_version(conn=conn)
        return _operator_bundle(await _aveli_bank_payload(version, conn=conn))


@operator_router.put("/assessments/aveli-quality-assurance/draft/questions")
async def put_aveli_draft_questions(payload: schemas.OperatorAveliQuestionsPut, current: AdminEntryUser):
    """Writes questions into Aveli's draft version by the operator's hand; never a model (Law 19)."""
    assessment_lighting.refuse_until_lit(surface="operator")
    try:
        version, _ = await assessments_repo.upsert_aveli_draft_questions(approved_by=str(current["id"]), questions=[{
            "question_id": str(item.id) if item.id else None, "position": item.position,
            "kind": item.kind, "prompt": item.prompt, "options": item.options,
            "explanation": item.explanation, "correct": item.correct,
        } for item in payload.questions])
    except RuntimeError as exc:
        raise _map_repo_error(exc, operator=True) from exc
    result = await _aveli_bank_payload(version)
    result["presentation"].update(presentation.command_status("assessment.operator.bank.saved"))
    return _operator_bundle(result)


@operator_router.post("/assessments/aveli-quality-assurance/publish", status_code=status.HTTP_201_CREATED)
async def publish_aveli_bank(current: AdminEntryUser):
    """Publishes Aveli's draft version; the database freezes it (Law 8, Law 18)."""
    assessment_lighting.refuse_until_lit(surface="operator")
    try:
        published = await assessments_repo.publish_aveli_draft(published_by=str(current["id"]))
    except assessments_repo.AveliDraftEmptyError as exc:
        raise _conflict(NO_DRAFT_CODE, operator=True) from exc
    except RuntimeError as exc:
        raise _map_repo_error(exc, operator=True) from exc
    version = int(published[0]["version"])
    return _operator_bundle(
        {"version": version, "question_count": len(published), "questions": published,
         "presentation": presentation.command_status("assessment.operator.bank.published", version=version)},
        status_code=status.HTTP_201_CREATED,
    )


@operator_router.post("/assessments/{assessment_id}/versions/{version}/approve")
async def approve_version(
    assessment_id: UUID, version: int, payload: OperatorVersionReviewRequest, current: AdminEntryUser
):
    """Record reading of this exact draft candidate; no bodyless HTTP approval."""
    assessment_lighting.refuse_until_lit(surface="operator")
    try:
        result = await operator_assessment_service.approve_version(
            assessment_id=str(assessment_id), version_number=version, operator_user_id=str(current["id"]),
            expected_review_revision=payload.review_revision,
            reviewed_question_ids=[str(value) for value in payload.reviewed_question_ids],
            submission_id=str(payload.submission_id) if payload.submission_id else None,
            command_id=str(payload.command_id) if payload.command_id else None)
    except operator_assessment_service.OperatorAssessmentRefused as exc:
        raise operator_refused(exc) from exc
    return _operator_bundle(result)
