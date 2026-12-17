"""DCSA01 operator inventory, exact version review and explicit title approval."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from ..permissions import AdminEntryUser
from ..services import assessment_lighting, text_catalog_service
from ..services import operator_assessment_service as service

router = APIRouter(prefix="/operator", tags=["operator-assessments"])


class OperatorVersionReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    review_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    reviewed_question_ids: list[UUID]
    submission_id: UUID | None = None
    command_id: UUID | None = None


class ReviewCommandRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: UUID
    expected_review_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class ReviewPublicationRequest(ReviewCommandRequest):
    submission_id: UUID


class ReviewReturnRequest(ReviewCommandRequest):
    reason: str = Field(min_length=1, max_length=2000)


class OperatorTitleApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_title: str = Field(min_length=1)
    expected_definition_updated_at: AwareDatetime


def bundled(payload: dict) -> JSONResponse:
    return JSONResponse(text_catalog_service.attach_text_bundles(
        jsonable_encoder(payload), [text_catalog_service.ASSESSMENT_OPERATOR_BUNDLE_ID],
        text_catalog_service.DEFAULT_LOCALE), headers={"Cache-Control": "no-store"})


def refused(exc: service.OperatorAssessmentRefused) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=jsonable_encoder(service.refusal_detail(exc)),
                         headers={"Cache-Control": "no-store"})


@router.get("/assessments")
async def read_inventory(current: AdminEntryUser, q: str | None = Query(default=None, max_length=200),
                         course_family_id: UUID | None = None, after: UUID | None = None):
    assessment_lighting.refuse_until_lit(surface="operator")
    try:
        return bundled(
            await service.inventory(
                q=q,
                course_family_id=str(course_family_id) if course_family_id else None,
                after=str(after) if after else None,
                actor_user_id=str(current["id"]),
            )
        )
    except service.OperatorAssessmentRefused as exc:
        raise refused(exc) from exc


@router.get("/assessments/{assessment_id}/versions/{version}")
async def read_version(assessment_id: UUID, version: int, current: AdminEntryUser):
    assessment_lighting.refuse_until_lit(surface="operator")
    try:
        return bundled(
            await service.read_version(
                assessment_id=str(assessment_id), version_number=version, actor_user_id=str(current["id"])
            )
        )
    except service.OperatorAssessmentRefused as exc:
        raise refused(exc) from exc


@router.post("/course-families/{family_id}/credential-definition/approve-title")
async def approve_title(family_id: UUID, payload: OperatorTitleApprovalRequest, current: AdminEntryUser):
    assessment_lighting.refuse_until_lit(surface="operator")
    try:
        return bundled(
            await service.approve_title(
                family_id=str(family_id),
                expected_title=payload.expected_title,
                expected_definition_updated_at=payload.expected_definition_updated_at,
                operator_user_id=str(current["id"]),
            )
        )
    except service.OperatorAssessmentRefused as exc:
        raise refused(exc) from exc


@router.post("/assessments/{assessment_id}/review-submissions/{submission_id}/return")
async def return_review(
    assessment_id: UUID, submission_id: UUID, payload: ReviewReturnRequest, current: AdminEntryUser
):
    from ..services import assessment_review_service as review

    assessment_lighting.refuse_until_lit(surface="operator")
    try:
        return bundled(
            await review.command(
                action="returned",
                assessment_id=str(assessment_id),
                submission_id=str(submission_id),
                actor_user_id=str(current["id"]),
                command_id=str(payload.command_id),
                expected_review_revision=payload.expected_review_revision,
                reason=payload.reason,
            )
        )
    except review.ReviewRefused as exc:
        raise refused(
            service.OperatorAssessmentRefused(
                exc.code,
                status_code=exc.status_code,
                facts={"reasons": exc.reasons, "question_ids": list(exc.question_ids)},
            )
        ) from exc
