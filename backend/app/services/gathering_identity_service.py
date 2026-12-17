from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import json
import logging
from typing import Any, Mapping
from uuid import UUID

from .. import schemas
from ..db import pool
from ..repositories import gatherings as gatherings_repo


logger = logging.getLogger(__name__)


class GatheringIdentityError(RuntimeError):
    pass


class GatheringNotFoundError(GatheringIdentityError):
    pass


class GatheringForbiddenError(GatheringIdentityError):
    pass


class GatheringConflictError(GatheringIdentityError):
    pass


class GatheringValidationError(GatheringIdentityError, ValueError):
    pass


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _jsonable(value[key]) for key in sorted(value)}
    if isinstance(value, list):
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


def _duration_end_at(payload: schemas.StudioGatheringIdentityRequest) -> datetime:
    return payload.starts_at + timedelta(minutes=payload.duration_minutes)


def _uuid_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(UUID(str(item))) for item in value]


def _normalized_audience_criteria(
    audience: schemas.StudioGatheringAudienceDefinitionRequest,
) -> dict[str, Any]:
    criteria = _jsonable(audience.criteria)
    if not isinstance(criteria, dict):
        raise GatheringValidationError("audience criteria must be an object")

    if audience.audience_type == "specific_classrooms":
        criteria["classroom_ids"] = _uuid_list(criteria.get("classroom_ids"))
    elif audience.audience_type == "course_families":
        criteria["course_family_ids"] = _uuid_list(criteria.get("course_family_ids"))

    return criteria


def _audience_fingerprint(
    audience: schemas.StudioGatheringAudienceDefinitionRequest,
) -> str:
    return _sha256_canonical(
        {
            "audience_type": audience.audience_type,
            "criteria": _normalized_audience_criteria(audience),
        }
    )


def _request_fingerprint(payload: schemas.StudioGatheringIdentityRequest) -> str:
    return _sha256_canonical(
        {
            "title": payload.title,
            "description": payload.description,
            "starts_at": payload.starts_at,
            "duration_minutes": payload.duration_minutes,
            "audience": {
                "audience_type": payload.audience.audience_type,
                "criteria": _normalized_audience_criteria(payload.audience),
            },
        }
    )


def _cancel_request_fingerprint(payload: schemas.StudioGatheringCancelRequest) -> str:
    return _sha256_canonical(
        {
            "action": "cancel_gathering",
            "reason_code": payload.reason_code,
        }
    )


def _audience_summary(
    row: Mapping[str, Any],
) -> schemas.GatheringAudienceDefinitionSummary:
    return schemas.GatheringAudienceDefinitionSummary(
        audience_definition_id=row["audience_definition_id"],
        gathering_id=row["gathering_id"],
        audience_type=row["audience_type"],
        criteria=dict(row.get("criteria") or {}),
        criteria_fingerprint=row["criteria_fingerprint"],
        definition_status=row["definition_status"],
    )


def _gathering_summary(
    *,
    gathering_row: Mapping[str, Any],
    audience_row: Mapping[str, Any],
) -> schemas.GatheringIdentitySummary:
    starts_at = gathering_row["scheduled_start_at"]
    ends_at = gathering_row["scheduled_end_at"]
    duration = ends_at - starts_at
    return schemas.GatheringIdentitySummary(
        gathering_id=gathering_row["gathering_id"],
        teacher_subject_id=gathering_row["teacher_subject_id"],
        title=str(gathering_row["title"]),
        description=gathering_row.get("description"),
        starts_at=starts_at,
        ends_at=ends_at,
        duration_minutes=max(1, int(duration.total_seconds() // 60)),
        lifecycle_status=gathering_row["lifecycle_status"],
        audience=_audience_summary(audience_row),
    )


async def _audience_or_conflict(
    gathering_id: str,
    *,
    conn: Any | None = None,
) -> gatherings_repo.GatheringAudienceDefinitionRow:
    audience = await gatherings_repo.get_audience_definition_for_gathering(
        gathering_id=gathering_id,
        conn=conn,
    )
    if audience is None:
        raise GatheringConflictError("gathering_audience_definition_missing")
    return audience


def _ensure_teacher_owner(
    gathering: Mapping[str, Any],
    *,
    teacher_id: str,
) -> None:
    if str(gathering.get("teacher_subject_id")) != teacher_id:
        raise GatheringForbiddenError("teacher_gathering_forbidden")


def _emit_gathering_event(
    *,
    event_type: str,
    result: str,
    gathering_id: str | None = None,
    teacher_id: str | None = None,
    audience_type: str | None = None,
    lifecycle_status: str | None = None,
    reason_code: str | None = None,
) -> None:
    logger.info(
        "cross_classroom_gathering_%s",
        event_type,
        extra={
            "cross_classroom_gathering": {
                "event_type": event_type,
                "result": result,
                "gathering_id": gathering_id,
                "teacher_id": teacher_id,
                "audience_type": audience_type,
                "lifecycle_status": lifecycle_status,
                "reason_code": reason_code,
                "authority_phase": "CG.2",
                "classroom_identity_authority": False,
                "audience_resolution": False,
                "eligible_classrooms": False,
                "eligible_learners": False,
                "home_projection": False,
                "replay_authority": False,
                "recording_authority": False,
                "provider_authority": False,
                "frontend_authority": False,
            }
        },
    )


def _definition_audit_metadata() -> dict[str, bool]:
    return {
        "audience_definition_only": True,
        "audience_resolution": False,
        "eligible_classrooms": False,
        "eligible_learners": False,
    }


def _teacher_intent_metadata(
    overrides: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "authority_phase": "CG.2",
        "audience_definition_only": True,
    }
    if overrides:
        metadata.update(dict(overrides))
    return metadata


async def create_gathering_in_transaction(
    payload: schemas.StudioGatheringIdentityRequest,
    *,
    teacher_id: str,
    conn: Any,
    gathering_id: str | None = None,
    teacher_intent_metadata: Mapping[str, Any] | None = None,
) -> schemas.StudioGatheringIdentityMutationResponse:
    scheduled_end_at = _duration_end_at(payload)
    if payload.starts_at >= scheduled_end_at:
        raise GatheringValidationError("gathering start must be before end")

    request_fingerprint = _request_fingerprint(payload)
    audience_criteria = _normalized_audience_criteria(payload.audience)
    criteria_fingerprint = _audience_fingerprint(payload.audience)

    existing = await gatherings_repo.get_gathering_by_request_id(
        teacher_subject_id=teacher_id,
        request_id=payload.request_id,
        conn=conn,
    )
    if existing is not None:
        if str(existing["request_fingerprint"]) != request_fingerprint:
            raise GatheringConflictError("gathering_request_conflict")
        audience = await _audience_or_conflict(
            str(existing["gathering_id"]),
            conn=conn,
        )
        return schemas.StudioGatheringIdentityMutationResponse(
            gathering=_gathering_summary(gathering_row=existing, audience_row=audience)
        )

    gathering = await gatherings_repo.create_gathering(
        gathering_id=gathering_id,
        teacher_subject_id=teacher_id,
        title=payload.title,
        description=payload.description,
        scheduled_start_at=payload.starts_at,
        scheduled_end_at=scheduled_end_at,
        lifecycle_status="scheduled",
        visibility_status="visible",
        teacher_intent_metadata=_teacher_intent_metadata(teacher_intent_metadata),
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        created_by_subject_id=teacher_id,
        conn=conn,
    )
    audience = await gatherings_repo.create_audience_definition(
        gathering_id=str(gathering["gathering_id"]),
        audience_type=payload.audience.audience_type,
        criteria=audience_criteria,
        criteria_fingerprint=criteria_fingerprint,
        created_by_subject_id=teacher_id,
        conn=conn,
    )
    await gatherings_repo.append_lifecycle_event(
        gathering_id=str(gathering["gathering_id"]),
        audience_definition_id=str(audience["audience_definition_id"]),
        event_type="gathering_created",
        previous_lifecycle_status=None,
        next_lifecycle_status="scheduled",
        actor_subject_id=teacher_id,
        reason_code=None,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_definition_audit_metadata(),
        conn=conn,
    )
    return schemas.StudioGatheringIdentityMutationResponse(
        gathering=_gathering_summary(gathering_row=gathering, audience_row=audience)
    )


async def update_gathering_in_transaction(
    gathering_id: str,
    payload: schemas.StudioGatheringIdentityRequest,
    *,
    teacher_id: str,
    conn: Any,
    create_if_missing: bool = False,
    teacher_intent_metadata: Mapping[str, Any] | None = None,
) -> schemas.StudioGatheringIdentityMutationResponse:
    scheduled_end_at = _duration_end_at(payload)
    if payload.starts_at >= scheduled_end_at:
        raise GatheringValidationError("gathering start must be before end")

    request_fingerprint = _request_fingerprint(payload)
    audience_criteria = _normalized_audience_criteria(payload.audience)
    criteria_fingerprint = _audience_fingerprint(payload.audience)

    gathering = await gatherings_repo.get_gathering_by_id_for_update(
        gathering_id=gathering_id,
        conn=conn,
    )
    if gathering is None:
        if not create_if_missing:
            raise GatheringNotFoundError("gathering_not_found")
        return await create_gathering_in_transaction(
            payload,
            teacher_id=teacher_id,
            conn=conn,
            gathering_id=gathering_id,
            teacher_intent_metadata=teacher_intent_metadata,
        )
    _ensure_teacher_owner(gathering, teacher_id=teacher_id)

    existing_event = await gatherings_repo.get_event_by_request_id(
        gathering_id=gathering_id,
        request_id=payload.request_id,
        conn=conn,
    )
    if existing_event is not None:
        if str(existing_event["request_fingerprint"]) != request_fingerprint:
            raise GatheringConflictError("gathering_request_conflict")
        audience = await _audience_or_conflict(gathering_id, conn=conn)
        return schemas.StudioGatheringIdentityMutationResponse(
            gathering=_gathering_summary(gathering_row=gathering, audience_row=audience)
        )

    if str(gathering.get("lifecycle_status")) != "scheduled":
        raise GatheringValidationError("gathering_not_editable")

    updated = await gatherings_repo.update_gathering(
        gathering_id=gathering_id,
        title=payload.title,
        description=payload.description,
        scheduled_start_at=payload.starts_at,
        scheduled_end_at=scheduled_end_at,
        request_fingerprint=request_fingerprint,
        updated_by_subject_id=teacher_id,
        conn=conn,
    )
    if updated is None:
        raise GatheringNotFoundError("gathering_not_found")

    audience = await gatherings_repo.update_audience_definition(
        gathering_id=gathering_id,
        audience_type=payload.audience.audience_type,
        criteria=audience_criteria,
        criteria_fingerprint=criteria_fingerprint,
        updated_by_subject_id=teacher_id,
        conn=conn,
    )
    if audience is None:
        raise GatheringConflictError("gathering_audience_definition_missing")

    await gatherings_repo.append_lifecycle_event(
        gathering_id=gathering_id,
        audience_definition_id=str(audience["audience_definition_id"]),
        event_type="gathering_updated",
        previous_lifecycle_status=str(gathering["lifecycle_status"]),
        next_lifecycle_status=str(updated["lifecycle_status"]),
        actor_subject_id=teacher_id,
        reason_code=None,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_definition_audit_metadata(),
        conn=conn,
    )
    return schemas.StudioGatheringIdentityMutationResponse(
        gathering=_gathering_summary(gathering_row=updated, audience_row=audience)
    )


async def cancel_gathering_in_transaction(
    gathering_id: str,
    payload: schemas.StudioGatheringCancelRequest,
    *,
    teacher_id: str,
    conn: Any,
    missing_ok: bool = False,
) -> schemas.StudioGatheringIdentityMutationResponse | None:
    request_fingerprint = _cancel_request_fingerprint(payload)
    gathering = await gatherings_repo.get_gathering_by_id_for_update(
        gathering_id=gathering_id,
        conn=conn,
    )
    if gathering is None:
        if missing_ok:
            return None
        raise GatheringNotFoundError("gathering_not_found")
    _ensure_teacher_owner(gathering, teacher_id=teacher_id)

    existing_event = await gatherings_repo.get_event_by_request_id(
        gathering_id=gathering_id,
        request_id=payload.request_id,
        conn=conn,
    )
    if existing_event is not None:
        if str(existing_event["request_fingerprint"]) != request_fingerprint:
            raise GatheringConflictError("gathering_request_conflict")
        audience = await _audience_or_conflict(gathering_id, conn=conn)
        return schemas.StudioGatheringIdentityMutationResponse(
            gathering=_gathering_summary(gathering_row=gathering, audience_row=audience)
        )

    if str(gathering.get("lifecycle_status")) == "cancelled":
        audience = await _audience_or_conflict(gathering_id, conn=conn)
        return schemas.StudioGatheringIdentityMutationResponse(
            gathering=_gathering_summary(gathering_row=gathering, audience_row=audience)
        )
    if str(gathering.get("lifecycle_status")) != "scheduled":
        raise GatheringValidationError("gathering_not_cancellable")

    cancelled = await gatherings_repo.cancel_gathering(
        gathering_id=gathering_id,
        updated_by_subject_id=teacher_id,
        conn=conn,
    )
    if cancelled is None:
        raise GatheringNotFoundError("gathering_not_found")

    audience = await _audience_or_conflict(gathering_id, conn=conn)
    await gatherings_repo.append_lifecycle_event(
        gathering_id=gathering_id,
        audience_definition_id=str(audience["audience_definition_id"]),
        event_type="gathering_cancelled",
        previous_lifecycle_status=str(gathering["lifecycle_status"]),
        next_lifecycle_status="cancelled",
        actor_subject_id=teacher_id,
        reason_code=payload.reason_code,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_definition_audit_metadata(),
        conn=conn,
    )
    return schemas.StudioGatheringIdentityMutationResponse(
        gathering=_gathering_summary(gathering_row=cancelled, audience_row=audience)
    )


async def create_gathering(
    payload: schemas.StudioGatheringIdentityRequest,
    *,
    teacher_id: str,
) -> schemas.StudioGatheringIdentityMutationResponse:
    scheduled_end_at = _duration_end_at(payload)
    if payload.starts_at >= scheduled_end_at:
        raise GatheringValidationError("gathering start must be before end")

    request_fingerprint = _request_fingerprint(payload)
    audience_criteria = _normalized_audience_criteria(payload.audience)
    criteria_fingerprint = _audience_fingerprint(payload.audience)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            existing = await gatherings_repo.get_gathering_by_request_id(
                teacher_subject_id=teacher_id,
                request_id=payload.request_id,
                conn=conn,
            )
            if existing is not None:
                if str(existing["request_fingerprint"]) != request_fingerprint:
                    raise GatheringConflictError("gathering_request_conflict")
                audience = await _audience_or_conflict(
                    str(existing["gathering_id"]),
                    conn=conn,
                )
                return schemas.StudioGatheringIdentityMutationResponse(
                    gathering=_gathering_summary(
                        gathering_row=existing,
                        audience_row=audience,
                    )
                )

            gathering = await gatherings_repo.create_gathering(
                teacher_subject_id=teacher_id,
                title=payload.title,
                description=payload.description,
                scheduled_start_at=payload.starts_at,
                scheduled_end_at=scheduled_end_at,
                lifecycle_status="scheduled",
                visibility_status="visible",
                teacher_intent_metadata={
                    "authority_phase": "CG.2",
                    "audience_definition_only": True,
                },
                request_id=payload.request_id,
                request_fingerprint=request_fingerprint,
                created_by_subject_id=teacher_id,
                conn=conn,
            )
            audience = await gatherings_repo.create_audience_definition(
                gathering_id=str(gathering["gathering_id"]),
                audience_type=payload.audience.audience_type,
                criteria=audience_criteria,
                criteria_fingerprint=criteria_fingerprint,
                created_by_subject_id=teacher_id,
                conn=conn,
            )
            await gatherings_repo.append_lifecycle_event(
                gathering_id=str(gathering["gathering_id"]),
                audience_definition_id=str(audience["audience_definition_id"]),
                event_type="gathering_created",
                previous_lifecycle_status=None,
                next_lifecycle_status="scheduled",
                actor_subject_id=teacher_id,
                reason_code=None,
                request_id=payload.request_id,
                request_fingerprint=request_fingerprint,
                audit_metadata={
                    "audience_definition_only": True,
                    "audience_resolution": False,
                    "eligible_classrooms": False,
                    "eligible_learners": False,
                },
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_gathering_event(
        event_type="created",
        result="accepted",
        gathering_id=str(gathering["gathering_id"]),
        teacher_id=teacher_id,
        audience_type=payload.audience.audience_type,
        lifecycle_status="scheduled",
    )
    return schemas.StudioGatheringIdentityMutationResponse(
        gathering=_gathering_summary(gathering_row=gathering, audience_row=audience)
    )


async def read_gathering(
    gathering_id: str,
    *,
    teacher_id: str,
) -> schemas.StudioGatheringIdentityResponse:
    gathering = await gatherings_repo.get_gathering_by_id(gathering_id=gathering_id)
    if gathering is None:
        raise GatheringNotFoundError("gathering_not_found")
    _ensure_teacher_owner(gathering, teacher_id=teacher_id)
    audience = await _audience_or_conflict(str(gathering["gathering_id"]))
    return schemas.StudioGatheringIdentityResponse(
        gathering=_gathering_summary(gathering_row=gathering, audience_row=audience)
    )


async def update_gathering(
    gathering_id: str,
    payload: schemas.StudioGatheringIdentityRequest,
    *,
    teacher_id: str,
) -> schemas.StudioGatheringIdentityMutationResponse:
    scheduled_end_at = _duration_end_at(payload)
    if payload.starts_at >= scheduled_end_at:
        raise GatheringValidationError("gathering start must be before end")

    request_fingerprint = _request_fingerprint(payload)
    audience_criteria = _normalized_audience_criteria(payload.audience)
    criteria_fingerprint = _audience_fingerprint(payload.audience)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            gathering = await gatherings_repo.get_gathering_by_id_for_update(
                gathering_id=gathering_id,
                conn=conn,
            )
            if gathering is None:
                raise GatheringNotFoundError("gathering_not_found")
            _ensure_teacher_owner(gathering, teacher_id=teacher_id)

            existing_event = await gatherings_repo.get_event_by_request_id(
                gathering_id=gathering_id,
                request_id=payload.request_id,
                conn=conn,
            )
            if existing_event is not None:
                if str(existing_event["request_fingerprint"]) != request_fingerprint:
                    raise GatheringConflictError("gathering_request_conflict")
                audience = await _audience_or_conflict(gathering_id, conn=conn)
                return schemas.StudioGatheringIdentityMutationResponse(
                    gathering=_gathering_summary(
                        gathering_row=gathering,
                        audience_row=audience,
                    )
                )

            if str(gathering.get("lifecycle_status")) != "scheduled":
                raise GatheringValidationError("gathering_not_editable")

            updated = await gatherings_repo.update_gathering(
                gathering_id=gathering_id,
                title=payload.title,
                description=payload.description,
                scheduled_start_at=payload.starts_at,
                scheduled_end_at=scheduled_end_at,
                request_fingerprint=request_fingerprint,
                updated_by_subject_id=teacher_id,
                conn=conn,
            )
            if updated is None:
                raise GatheringNotFoundError("gathering_not_found")

            audience = await gatherings_repo.update_audience_definition(
                gathering_id=gathering_id,
                audience_type=payload.audience.audience_type,
                criteria=audience_criteria,
                criteria_fingerprint=criteria_fingerprint,
                updated_by_subject_id=teacher_id,
                conn=conn,
            )
            if audience is None:
                raise GatheringConflictError("gathering_audience_definition_missing")

            await gatherings_repo.append_lifecycle_event(
                gathering_id=gathering_id,
                audience_definition_id=str(audience["audience_definition_id"]),
                event_type="gathering_updated",
                previous_lifecycle_status=str(gathering["lifecycle_status"]),
                next_lifecycle_status=str(updated["lifecycle_status"]),
                actor_subject_id=teacher_id,
                reason_code=None,
                request_id=payload.request_id,
                request_fingerprint=request_fingerprint,
                audit_metadata={
                    "audience_definition_only": True,
                    "audience_resolution": False,
                    "eligible_classrooms": False,
                    "eligible_learners": False,
                },
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_gathering_event(
        event_type="updated",
        result="accepted",
        gathering_id=gathering_id,
        teacher_id=teacher_id,
        audience_type=payload.audience.audience_type,
        lifecycle_status=str(updated["lifecycle_status"]),
    )
    return schemas.StudioGatheringIdentityMutationResponse(
        gathering=_gathering_summary(gathering_row=updated, audience_row=audience)
    )


async def cancel_gathering(
    gathering_id: str,
    payload: schemas.StudioGatheringCancelRequest,
    *,
    teacher_id: str,
) -> schemas.StudioGatheringIdentityMutationResponse:
    request_fingerprint = _cancel_request_fingerprint(payload)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            gathering = await gatherings_repo.get_gathering_by_id_for_update(
                gathering_id=gathering_id,
                conn=conn,
            )
            if gathering is None:
                raise GatheringNotFoundError("gathering_not_found")
            _ensure_teacher_owner(gathering, teacher_id=teacher_id)

            existing_event = await gatherings_repo.get_event_by_request_id(
                gathering_id=gathering_id,
                request_id=payload.request_id,
                conn=conn,
            )
            if existing_event is not None:
                if str(existing_event["request_fingerprint"]) != request_fingerprint:
                    raise GatheringConflictError("gathering_request_conflict")
                audience = await _audience_or_conflict(gathering_id, conn=conn)
                return schemas.StudioGatheringIdentityMutationResponse(
                    gathering=_gathering_summary(
                        gathering_row=gathering,
                        audience_row=audience,
                    )
                )

            if str(gathering.get("lifecycle_status")) == "cancelled":
                audience = await _audience_or_conflict(gathering_id, conn=conn)
                return schemas.StudioGatheringIdentityMutationResponse(
                    gathering=_gathering_summary(
                        gathering_row=gathering,
                        audience_row=audience,
                    )
                )
            if str(gathering.get("lifecycle_status")) != "scheduled":
                raise GatheringValidationError("gathering_not_cancellable")

            cancelled = await gatherings_repo.cancel_gathering(
                gathering_id=gathering_id,
                updated_by_subject_id=teacher_id,
                conn=conn,
            )
            if cancelled is None:
                raise GatheringNotFoundError("gathering_not_found")

            audience = await _audience_or_conflict(gathering_id, conn=conn)
            await gatherings_repo.append_lifecycle_event(
                gathering_id=gathering_id,
                audience_definition_id=str(audience["audience_definition_id"]),
                event_type="gathering_cancelled",
                previous_lifecycle_status=str(gathering["lifecycle_status"]),
                next_lifecycle_status="cancelled",
                actor_subject_id=teacher_id,
                reason_code=payload.reason_code,
                request_id=payload.request_id,
                request_fingerprint=request_fingerprint,
                audit_metadata={
                    "audience_definition_only": True,
                    "audience_resolution": False,
                    "eligible_classrooms": False,
                    "eligible_learners": False,
                },
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_gathering_event(
        event_type="cancelled",
        result="accepted",
        gathering_id=gathering_id,
        teacher_id=teacher_id,
        audience_type=str(audience["audience_type"]),
        lifecycle_status="cancelled",
        reason_code=payload.reason_code,
    )
    return schemas.StudioGatheringIdentityMutationResponse(
        gathering=_gathering_summary(gathering_row=cancelled, audience_row=audience)
    )
