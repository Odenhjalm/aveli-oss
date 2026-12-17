from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import logging
import re
from typing import Any, Mapping
from uuid import UUID

from .. import schemas
from ..db import pool
from ..repositories import audience_resolutions as audience_repo


logger = logging.getLogger(__name__)


class AudienceResolutionError(RuntimeError):
    pass


class AudienceResolutionNotFoundError(AudienceResolutionError):
    pass


class AudienceResolutionForbiddenError(AudienceResolutionError):
    pass


class AudienceResolutionConflictError(AudienceResolutionError):
    pass


class AudienceResolutionValidationError(AudienceResolutionError, ValueError):
    pass


@dataclass(frozen=True)
class ResolutionPlan:
    status: str
    classrooms: tuple[dict[str, Any], ...]
    learners: tuple[dict[str, Any], ...]
    failure_code: str | None = None
    failure_detail: str | None = None


@dataclass(frozen=True)
class AudienceResolutionMutationResult:
    context: Mapping[str, Any]
    resolution: Mapping[str, Any]
    emitted: bool


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): _jsonable(value[key]) for key in sorted(value)}
    if isinstance(value, Sequence) and not isinstance(value, str | bytes | bytearray):
        return [_jsonable(item) for item in value]
    return value


def _sha256_canonical(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        _jsonable(dict(value)),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _uuid_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized: list[str] = []
    for item in value:
        try:
            normalized.append(str(UUID(str(item))))
        except (TypeError, ValueError) as exc:
            raise AudienceResolutionValidationError("audience_uuid_list_invalid") from exc
    return sorted(dict.fromkeys(normalized))


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    normalized = [str(item).strip() for item in value]
    return sorted(dict.fromkeys(item for item in normalized if item))


def _criteria(context: Mapping[str, Any]) -> dict[str, Any]:
    criteria = context.get("criteria") or {}
    if not isinstance(criteria, dict):
        raise AudienceResolutionValidationError("audience_criteria_invalid")
    return dict(criteria)


def _input_fingerprint(context: Mapping[str, Any]) -> str:
    return _sha256_canonical(
        {
            "gathering_id": context.get("gathering_id"),
            "teacher_subject_id": context.get("teacher_subject_id"),
            "gathering_lifecycle_status": context.get("gathering_lifecycle_status"),
            "audience_definition_id": context.get("audience_definition_id"),
            "audience_type": context.get("audience_type"),
            "criteria_fingerprint": context.get("criteria_fingerprint"),
            "definition_status": context.get("definition_status"),
        }
    )


def _request_fingerprint(
    *,
    request_id: str,
    input_fingerprint: str,
) -> str:
    return _sha256_canonical(
        {
            "action": "resolve_audience",
            "request_id": request_id,
            "input_fingerprint": input_fingerprint,
        }
    )


def _stage_position(criteria: Mapping[str, Any]) -> int | None:
    for key in ("group_position", "stage_position"):
        raw = criteria.get(key)
        if raw is None:
            continue
        try:
            parsed = int(str(raw).strip())
        except ValueError:
            return None
        return parsed if parsed >= 0 else None

    stage_code = str(criteria.get("stage_code") or "").strip().lower()
    if not stage_code:
        return None
    match = re.search(r"(\d+)", stage_code)
    if match is None:
        return None
    return int(match.group(1))


def stage_position_from_criteria(criteria: Mapping[str, Any]) -> int | None:
    """Share the progression criteria parser with audience expansion."""
    return _stage_position(criteria)


def _blocked(
    *,
    failure_code: str,
    failure_detail: str | None = None,
) -> ResolutionPlan:
    return ResolutionPlan(
        status="blocked",
        classrooms=(),
        learners=(),
        failure_code=failure_code,
        failure_detail=failure_detail,
    )


def _unavailable(
    *,
    failure_code: str,
    failure_detail: str | None = None,
) -> ResolutionPlan:
    return ResolutionPlan(
        status="unavailable",
        classrooms=(),
        learners=(),
        failure_code=failure_code,
        failure_detail=failure_detail,
    )


def _current(
    *,
    classrooms: Sequence[dict[str, Any]],
    learners: Sequence[dict[str, Any]],
) -> ResolutionPlan:
    return ResolutionPlan(
        status="current",
        classrooms=tuple(_dedupe_classrooms(classrooms)),
        learners=tuple(_dedupe_learners(learners)),
    )


def _dedupe_classrooms(classrooms: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for classroom in classrooms:
        classroom_id = str(classroom.get("classroom_id") or "").strip()
        if not classroom_id or classroom_id in by_id:
            continue
        by_id[classroom_id] = {
            "classroom_id": classroom_id,
            "reason_code": str(classroom["reason_code"]),
            "source_authority": str(classroom["source_authority"]),
            "source_snapshot": dict(classroom.get("source_snapshot") or {}),
        }
    return [by_id[classroom_id] for classroom_id in sorted(by_id)]


def _dedupe_learners(learners: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for learner in learners:
        learner_id = str(learner.get("learner_subject_id") or "").strip()
        if not learner_id or learner_id in by_id:
            continue
        by_id[learner_id] = {
            "learner_subject_id": learner_id,
            "reason_code": str(learner["reason_code"]),
            "source_authority": str(learner["source_authority"]),
            "source_snapshot": dict(learner.get("source_snapshot") or {}),
        }
    return [by_id[learner_id] for learner_id in sorted(by_id)]


def _classroom_ids(classrooms: Sequence[dict[str, Any]]) -> list[str]:
    return [str(classroom["classroom_id"]) for classroom in _dedupe_classrooms(classrooms)]


def _event_type(status: str) -> str:
    if status == "current":
        return "resolution_completed"
    if status == "blocked":
        return "resolution_blocked"
    return "resolution_unavailable"


async def _resolve_specific_classrooms(
    *,
    criteria: Mapping[str, Any],
    teacher_id: str,
    conn: Any,
) -> ResolutionPlan:
    requested_ids = _uuid_list(criteria.get("classroom_ids"))
    if not requested_ids:
        return _blocked(failure_code="specific_classrooms_missing")

    classrooms = await audience_repo.list_active_classrooms_for_ids(
        classroom_ids=requested_ids,
        teacher_id=teacher_id,
        conn=conn,
    )
    resolved_ids = set(_classroom_ids(classrooms))
    missing = sorted(set(requested_ids) - resolved_ids)
    if missing:
        return _blocked(
            failure_code="classroom_source_unavailable",
            failure_detail="one_or_more_classrooms_not_active_for_teacher",
        )
    learners = await audience_repo.list_learners_for_classrooms(
        classroom_ids=requested_ids,
        teacher_id=teacher_id,
        reason_code="specific_classroom_enrollment",
        conn=conn,
    )
    return _current(classrooms=classrooms, learners=learners)


async def _resolve_course_families(
    *,
    criteria: Mapping[str, Any],
    teacher_id: str,
    conn: Any,
) -> ResolutionPlan:
    requested_ids = _uuid_list(criteria.get("course_family_ids"))
    if not requested_ids:
        return _blocked(failure_code="course_families_missing")

    valid_ids = await audience_repo.list_valid_course_family_ids(
        course_family_ids=requested_ids,
        teacher_id=teacher_id,
        conn=conn,
    )
    missing = sorted(set(requested_ids) - set(valid_ids))
    if missing:
        return _blocked(
            failure_code="course_family_source_unavailable",
            failure_detail="one_or_more_course_families_not_owned_by_teacher",
        )
    classrooms = await audience_repo.list_active_classrooms_for_course_families(
        course_family_ids=requested_ids,
        teacher_id=teacher_id,
        reason_code="course_family_match",
        conn=conn,
    )
    learners = await audience_repo.list_learners_for_classrooms(
        classroom_ids=_classroom_ids(classrooms),
        teacher_id=teacher_id,
        reason_code="course_family_enrollment",
        conn=conn,
    )
    return _current(classrooms=classrooms, learners=learners)


async def _resolve_intro_learners(
    *,
    teacher_id: str,
    conn: Any,
) -> ResolutionPlan:
    classrooms = await audience_repo.list_active_intro_classrooms(
        teacher_id=teacher_id,
        conn=conn,
    )
    learners = await audience_repo.list_learners_for_classrooms(
        classroom_ids=_classroom_ids(classrooms),
        teacher_id=teacher_id,
        reason_code="intro_learner_enrollment",
        conn=conn,
    )
    return _current(classrooms=classrooms, learners=learners)


async def _resolve_progression_stage(
    *,
    criteria: Mapping[str, Any],
    teacher_id: str,
    conn: Any,
) -> ResolutionPlan:
    group_position = _stage_position(criteria)
    if group_position is None:
        return _blocked(failure_code="progression_stage_missing")
    classrooms = await audience_repo.list_active_progression_classrooms(
        teacher_id=teacher_id,
        group_position=group_position,
        conn=conn,
    )
    learners = await audience_repo.list_learners_for_classrooms(
        classroom_ids=_classroom_ids(classrooms),
        teacher_id=teacher_id,
        reason_code="progression_stage_enrollment",
        conn=conn,
    )
    return _current(classrooms=classrooms, learners=learners)


async def _resolve_membership_tier(
    *,
    criteria: Mapping[str, Any],
    teacher_id: str,
    conn: Any,
) -> ResolutionPlan:
    membership_tier_ids = _string_list(criteria.get("membership_tier_ids"))
    if not membership_tier_ids:
        return _blocked(failure_code="membership_tier_missing")
    classrooms = await audience_repo.list_active_classrooms_for_teacher(
        teacher_id=teacher_id,
        reason_code="membership_tier_teacher_classroom_scope",
        conn=conn,
    )
    learners = await audience_repo.list_membership_filtered_learners_for_classrooms(
        classroom_ids=_classroom_ids(classrooms),
        membership_tier_ids=membership_tier_ids,
        teacher_id=teacher_id,
        conn=conn,
    )
    return _current(classrooms=classrooms, learners=learners)


async def _resolve_teacher_selection(
    *,
    criteria: Mapping[str, Any],
    teacher_id: str,
    conn: Any,
) -> ResolutionPlan:
    selected_classroom_ids = _uuid_list(criteria.get("classroom_ids"))
    selected_learner_ids = _uuid_list(criteria.get("learner_ids"))
    if not selected_classroom_ids and not selected_learner_ids:
        return _unavailable(failure_code="teacher_selection_source_unavailable")

    classrooms: list[dict[str, Any]] = []
    learners: list[dict[str, Any]] = []
    if selected_classroom_ids:
        classroom_rows = await audience_repo.list_active_classrooms_for_ids(
            classroom_ids=selected_classroom_ids,
            teacher_id=teacher_id,
            conn=conn,
        )
        resolved_ids = set(_classroom_ids(classroom_rows))
        if sorted(set(selected_classroom_ids) - resolved_ids):
            return _blocked(failure_code="teacher_selected_classroom_unavailable")
        classrooms.extend(classroom_rows)
        learners.extend(
            await audience_repo.list_learners_for_classrooms(
                classroom_ids=selected_classroom_ids,
                teacher_id=teacher_id,
                reason_code="teacher_selected_classroom_enrollment",
                conn=conn,
            )
        )

    if selected_learner_ids:
        classrooms.extend(
            await audience_repo.list_active_classrooms_for_teacher_learners(
                learner_ids=selected_learner_ids,
                teacher_id=teacher_id,
                conn=conn,
            )
        )
        learners.extend(
            await audience_repo.list_selected_learners_for_teacher(
                learner_ids=selected_learner_ids,
                teacher_id=teacher_id,
                conn=conn,
            )
        )
    return _current(classrooms=classrooms, learners=learners)


async def _resolve_dynamic_audience(
    *,
    criteria: Mapping[str, Any],
    teacher_id: str,
    conn: Any,
) -> ResolutionPlan:
    dynamic_key = str(criteria.get("dynamic_key") or "").strip().lower()
    if criteria.get("dynamic_key") == "all_registered_accounts":
        classroom_ids = _uuid_list(criteria.get("classroom_ids"))
        if len(classroom_ids) != 1:
            return _blocked(failure_code="invitation_classroom_missing")
        classrooms = await audience_repo.list_active_classrooms_for_ids(
            classroom_ids=classroom_ids,
            teacher_id=teacher_id,
            conn=conn,
        )
        if not classrooms:
            return _blocked(failure_code="classroom_source_unavailable")
        learners = await audience_repo.list_registered_accounts(
            classroom_id=classroom_ids[0],
            teacher_id=teacher_id,
            conn=conn,
        )
        return _current(classrooms=classrooms, learners=learners)
    if dynamic_key in {"all_teacher_learners", "all_active_learners"}:
        classrooms = await audience_repo.list_active_classrooms_for_teacher(
            teacher_id=teacher_id,
            reason_code="dynamic_teacher_learner_scope",
            conn=conn,
        )
        learners = await audience_repo.list_learners_for_classrooms(
            classroom_ids=_classroom_ids(classrooms),
            teacher_id=teacher_id,
            reason_code="dynamic_teacher_learner_enrollment",
            conn=conn,
        )
        return _current(classrooms=classrooms, learners=learners)
    if dynamic_key == "intro_learners":
        return await _resolve_intro_learners(teacher_id=teacher_id, conn=conn)
    return _unavailable(failure_code="dynamic_audience_source_unavailable")


async def _resolve_for_audience(
    context: Mapping[str, Any],
    *,
    conn: Any,
) -> ResolutionPlan:
    teacher_id = str(context["teacher_subject_id"])
    criteria = _criteria(context)
    audience_type = str(context["audience_type"])

    if audience_type == "specific_classrooms":
        return await _resolve_specific_classrooms(
            criteria=criteria,
            teacher_id=teacher_id,
            conn=conn,
        )
    if audience_type == "course_families":
        return await _resolve_course_families(
            criteria=criteria,
            teacher_id=teacher_id,
            conn=conn,
        )
    if audience_type == "intro_learners":
        return await _resolve_intro_learners(teacher_id=teacher_id, conn=conn)
    if audience_type == "progression_stage":
        return await _resolve_progression_stage(
            criteria=criteria,
            teacher_id=teacher_id,
            conn=conn,
        )
    if audience_type == "membership_tier":
        return await _resolve_membership_tier(
            criteria=criteria,
            teacher_id=teacher_id,
            conn=conn,
        )
    if audience_type == "teacher_selection":
        return await _resolve_teacher_selection(
            criteria=criteria,
            teacher_id=teacher_id,
            conn=conn,
        )
    if audience_type == "dynamic_audience":
        return await _resolve_dynamic_audience(
            criteria=criteria,
            teacher_id=teacher_id,
            conn=conn,
        )
    if audience_type == "future_cohort":
        return _unavailable(failure_code="future_cohort_source_unavailable")
    return _unavailable(failure_code="audience_type_unavailable")


async def plan_for_definition(
    *,
    audience_type: str,
    criteria: Mapping[str, Any],
    teacher_id: str,
    conn: Any,
) -> ResolutionPlan:
    """Resolve one Audience definition without persisting anything.

    Exposed so the teacher's audience preview reads the resolution this
    definition *would* produce through the resolver itself, rather than through
    a second implementation of it that could drift. Nothing here writes: the
    plan is the same value `_resolve_audience_in_connection` computes before it
    decides what to store.
    """
    return await _resolve_for_audience(
        {
            "teacher_subject_id": teacher_id,
            "audience_type": audience_type,
            "criteria": dict(criteria),
        },
        conn=conn,
    )


def _classroom_summary(
    row: Mapping[str, Any],
) -> schemas.GatheringEligibleClassroomSummary:
    return schemas.GatheringEligibleClassroomSummary(
        eligibility_id=row["eligibility_id"],
        gathering_id=row["gathering_id"],
        audience_definition_id=row["audience_definition_id"],
        classroom_id=row["classroom_id"],
        eligibility_state=row["eligibility_state"],
        reason_code=row["reason_code"],
        source_authority=row["source_authority"],
        source_snapshot=dict(row.get("source_snapshot") or {}),
        created_at=row["created_at"],
    )


def _learner_summary(
    row: Mapping[str, Any],
) -> schemas.GatheringEligibleLearnerSummary:
    return schemas.GatheringEligibleLearnerSummary(
        eligibility_id=row["eligibility_id"],
        gathering_id=row["gathering_id"],
        audience_definition_id=row["audience_definition_id"],
        learner_subject_id=row["learner_subject_id"],
        eligibility_state=row["eligibility_state"],
        reason_code=row["reason_code"],
        source_authority=row["source_authority"],
        source_snapshot=dict(row.get("source_snapshot") or {}),
        created_at=row["created_at"],
    )


def _resolution_summary(
    *,
    row: Mapping[str, Any],
    classrooms: Sequence[Mapping[str, Any]],
    learners: Sequence[Mapping[str, Any]],
) -> schemas.GatheringAudienceResolutionSummary:
    return schemas.GatheringAudienceResolutionSummary(
        resolution_id=row["resolution_id"],
        gathering_id=row["gathering_id"],
        audience_definition_id=row["audience_definition_id"],
        resolution_status=row["resolution_status"],
        audience_type=row["audience_type"],
        criteria_fingerprint=row["criteria_fingerprint"],
        input_fingerprint=row["input_fingerprint"],
        request_id=row["request_id"],
        request_fingerprint=row["request_fingerprint"],
        eligible_classroom_count=row["eligible_classroom_count"],
        # The learner rows are the authority for how many learners a Gathering
        # has, so the count is taken from the rows this summary is built from
        # rather than from `resolution.eligible_learner_count`. The column is
        # still written, but nothing reads it back: a stored number can drift
        # from the rows that govern admission, and a derived one cannot.
        eligible_learner_count=len(learners),
        failure_code=row.get("failure_code"),
        failure_detail=row.get("failure_detail"),
        resolution_metadata=dict(row.get("resolution_metadata") or {}),
        resolved_by_subject_id=row.get("resolved_by_subject_id"),
        resolved_at=row["resolved_at"],
        stale_at=row.get("stale_at"),
        eligible_classrooms=[_classroom_summary(item) for item in classrooms],
        eligible_learners=[
            _learner_summary(item)
            for item in learners
            if item.get("reason_code") != "registered_account_invitation"
        ],
    )


async def _summary_for_resolution(
    row: Mapping[str, Any],
) -> schemas.GatheringAudienceResolutionSummary:
    resolution_id = str(row["resolution_id"])
    classrooms = await audience_repo.list_resolution_classrooms(
        resolution_id=resolution_id,
    )
    learners = await audience_repo.list_resolution_learners(
        resolution_id=resolution_id,
    )
    return _resolution_summary(row=row, classrooms=classrooms, learners=learners)


def _emit_resolution_event(
    *,
    event_type: str,
    result: str,
    gathering_id: str,
    audience_definition_id: str,
    teacher_id: str,
    audience_type: str,
    resolution_status: str,
    classroom_count: int,
    learner_count: int,
    reason_code: str | None = None,
) -> None:
    logger.info(
        "cross_classroom_audience_resolution_%s",
        event_type,
        extra={
            "cross_classroom_audience_resolution": {
                "event_type": event_type,
                "result": result,
                "gathering_id": gathering_id,
                "audience_definition_id": audience_definition_id,
                "teacher_id": teacher_id,
                "audience_type": audience_type,
                "resolution_status": resolution_status,
                "eligible_classroom_count": classroom_count,
                "eligible_learner_count": learner_count,
                "reason_code": reason_code,
                "authority_phase": "CG.3",
                "owns_resolution_only": True,
                "gathering_authority": False,
                "audience_definition_authority": False,
                "classroom_identity_authority": False,
                "learner_identity_authority": False,
                "home_projection": False,
                "celestial_timeline": False,
                "replay_authority": False,
                "recording_authority": False,
                "notification_authority": False,
                "provider_authority": False,
                "live_broadcast_authority": False,
                "frontend_authority": False,
            }
        },
    )


async def resolve_audience(
    gathering_id: str,
    payload: schemas.StudioAudienceResolutionRequest,
    *,
    teacher_id: str,
) -> schemas.StudioAudienceResolutionMutationResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            result = await _resolve_audience_in_connection(
                gathering_id=gathering_id,
                payload=payload,
                teacher_id=teacher_id,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    classrooms = await audience_repo.list_resolution_classrooms(
        resolution_id=str(result.resolution["resolution_id"]),
    )
    learners = await audience_repo.list_resolution_learners(
        resolution_id=str(result.resolution["resolution_id"]),
    )
    summary = _resolution_summary(
        row=result.resolution,
        classrooms=classrooms,
        learners=learners,
    )
    if result.emitted:
        _emit_resolution_event(
            event_type="resolved",
            result="accepted",
            gathering_id=str(result.context["gathering_id"]),
            audience_definition_id=str(result.context["audience_definition_id"]),
            teacher_id=teacher_id,
            audience_type=str(result.context["audience_type"]),
            resolution_status=summary.resolution_status,
            classroom_count=summary.eligible_classroom_count,
            learner_count=summary.eligible_learner_count,
            reason_code=summary.failure_code,
        )
    return schemas.StudioAudienceResolutionMutationResponse(
        audience_resolution=summary,
    )


async def resolve_audience_in_transaction(
    gathering_id: str,
    payload: schemas.StudioAudienceResolutionRequest,
    *,
    teacher_id: str,
    conn: Any,
) -> AudienceResolutionMutationResult:
    return await _resolve_audience_in_connection(
        gathering_id=gathering_id,
        payload=payload,
        teacher_id=teacher_id,
        conn=conn,
    )


async def _resolve_audience_in_connection(
    *,
    gathering_id: str,
    payload: schemas.StudioAudienceResolutionRequest,
    teacher_id: str,
    conn: Any,
) -> AudienceResolutionMutationResult:
    request_id = payload.request_id.strip()
    context = await audience_repo.get_audience_context_for_update(
        gathering_id=gathering_id,
        conn=conn,
    )
    if context is None:
        raise AudienceResolutionNotFoundError("gathering_not_found")
    if str(context["teacher_subject_id"]) != teacher_id:
        raise AudienceResolutionForbiddenError("teacher_gathering_forbidden")

    input_fingerprint = _input_fingerprint(context)
    request_fingerprint = _request_fingerprint(
        request_id=request_id,
        input_fingerprint=input_fingerprint,
    )

    existing_event = await audience_repo.get_event_by_request_id(
        audience_definition_id=str(context["audience_definition_id"]),
        request_id=request_id,
        conn=conn,
    )
    if existing_event is not None:
        if str(existing_event["request_fingerprint"]) != request_fingerprint:
            raise AudienceResolutionConflictError(
                "audience_resolution_request_conflict"
            )
        current = await audience_repo.get_resolution_for_update(
            audience_definition_id=str(context["audience_definition_id"]),
            conn=conn,
        )
        if current is None:
            raise AudienceResolutionConflictError(
                "audience_resolution_missing_for_request"
            )
        return AudienceResolutionMutationResult(
            context=context,
            resolution=current,
            emitted=False,
        )

    previous = await audience_repo.get_resolution_for_update(
        audience_definition_id=str(context["audience_definition_id"]),
        conn=conn,
    )
    plan = await _resolve_for_audience(context, conn=conn)
    resolution = await audience_repo.upsert_resolution(
        gathering_id=str(context["gathering_id"]),
        audience_definition_id=str(context["audience_definition_id"]),
        resolution_status=plan.status,
        audience_type=str(context["audience_type"]),
        criteria_fingerprint=str(context["criteria_fingerprint"]),
        input_fingerprint=input_fingerprint,
        request_id=request_id,
        request_fingerprint=request_fingerprint,
        eligible_classroom_count=len(plan.classrooms),
        eligible_learner_count=len(plan.learners),
        failure_code=plan.failure_code,
        failure_detail=plan.failure_detail,
        resolution_metadata={
            "authority_phase": "CG.3",
            "output": "eligible_classrooms_and_eligible_learners_only",
            "consumer_projection_created": False,
        },
        resolved_by_subject_id=teacher_id,
        conn=conn,
    )
    await audience_repo.delete_resolution_outputs(
        resolution_id=str(resolution["resolution_id"]),
        conn=conn,
    )
    if plan.status == "current":
        await audience_repo.insert_classroom_outputs(
            resolution_id=str(resolution["resolution_id"]),
            gathering_id=str(context["gathering_id"]),
            audience_definition_id=str(context["audience_definition_id"]),
            classrooms=plan.classrooms,
            conn=conn,
        )
        await audience_repo.insert_learner_outputs(
            resolution_id=str(resolution["resolution_id"]),
            gathering_id=str(context["gathering_id"]),
            audience_definition_id=str(context["audience_definition_id"]),
            learners=plan.learners,
            conn=conn,
        )
    await audience_repo.append_resolution_event(
        resolution_id=str(resolution["resolution_id"]),
        gathering_id=str(context["gathering_id"]),
        audience_definition_id=str(context["audience_definition_id"]),
        event_type=_event_type(plan.status),
        previous_resolution_status=(
            str(previous["resolution_status"]) if previous else None
        ),
        next_resolution_status=plan.status,
        actor_subject_id=teacher_id,
        request_id=request_id,
        request_fingerprint=request_fingerprint,
        input_fingerprint=input_fingerprint,
        event_metadata={
            "authority_phase": "CG.3",
            "eligible_classroom_count": len(plan.classrooms),
            "eligible_learner_count": len(plan.learners),
            "home_projection": False,
            "classroom_projection": False,
            "replay_projection": False,
            "recording_projection": False,
            "notification_projection": False,
            "provider_projection": False,
        },
        conn=conn,
    )
    return AudienceResolutionMutationResult(
        context=context,
        resolution=resolution,
        emitted=True,
    )


async def read_resolution(
    gathering_id: str,
    *,
    teacher_id: str,
) -> schemas.StudioAudienceResolutionResponse:
    context = await audience_repo.get_audience_context(gathering_id=gathering_id)
    if context is None:
        raise AudienceResolutionNotFoundError("gathering_not_found")
    if str(context["teacher_subject_id"]) != teacher_id:
        raise AudienceResolutionForbiddenError("teacher_gathering_forbidden")
    resolution = await audience_repo.get_current_resolution(
        audience_definition_id=str(context["audience_definition_id"]),
    )
    if resolution is None:
        raise AudienceResolutionNotFoundError("audience_resolution_not_found")
    return schemas.StudioAudienceResolutionResponse(
        audience_resolution=await _summary_for_resolution(resolution),
    )
