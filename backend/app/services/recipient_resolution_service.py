from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
import hashlib
import json
import logging
from typing import Any
from uuid import UUID

from ..db import pool
from ..repositories import communication_campaigns as campaign_repo
from ..repositories import communication_intents as intent_repo
from ..repositories import communication_recipients as recipient_repo
from ..schemas.communication_recipients import (
    CommunicationRecipientSummary,
    RecipientResolutionCapabilityClassification,
    RecipientResolutionMutationResponse,
    RecipientResolutionRequest,
    RecipientResolutionResponse,
    RecipientResolutionSummary,
)


logger = logging.getLogger(__name__)

AUTHORITY_PHASE = "CP.5"
AUTHORITY_OWNER = "backend_recipient_resolution_authority"

_FUTURE_SOURCE_KINDS = {
    "future_marketplace_audience",
    "future_community_audience",
    "ai_generated_group",
}


class RecipientResolutionError(RuntimeError):
    pass


class RecipientResolutionNotFoundError(RecipientResolutionError):
    pass


class RecipientResolutionConflictError(RecipientResolutionError):
    pass


class RecipientResolutionValidationError(RecipientResolutionError, ValueError):
    pass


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


def _uuid_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list | tuple | set):
        raise RecipientResolutionValidationError("recipient_resolution_uuid_list_invalid")
    normalized: list[str] = []
    for item in value:
        try:
            normalized.append(str(UUID(str(item))))
        except (TypeError, ValueError) as exc:
            raise RecipientResolutionValidationError(
                "recipient_resolution_uuid_list_invalid"
            ) from exc
    return tuple(sorted(dict.fromkeys(normalized)))


def _string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list | tuple | set):
        raise RecipientResolutionValidationError("recipient_resolution_string_list_invalid")
    normalized = [str(item).strip() for item in value]
    return tuple(sorted(dict.fromkeys(item for item in normalized if item)))


def _source_fingerprint(payload: RecipientResolutionRequest) -> str:
    return _sha256_canonical(
        {
            "source_kind": payload.source_kind,
            "source_refs": payload.source_refs,
            "explicit_recipients": [
                recipient.model_dump(mode="json")
                for recipient in payload.explicit_recipients
            ],
        }
    )


def _request_fingerprint(payload: RecipientResolutionRequest) -> str:
    return _sha256_canonical(
        {
            "action": "resolve_communication_recipients",
            "communication_intent_id": payload.communication_intent_id,
            "communication_campaign_id": payload.communication_campaign_id,
            "request_id": payload.request_id,
            "source_fingerprint": _source_fingerprint(payload),
        }
    )


def _audit_metadata() -> dict[str, Any]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "recipient_resolution": True,
        "resolved_recipients_output": True,
        "communication_intent_truth": False,
        "communication_campaign_orchestration": False,
        "channel_routing": False,
        "delivery": False,
        "delivery_evidence": False,
        "history": False,
        "recovery": False,
        "provider_authority": False,
        "frontend_authority": False,
    }


def _recipient_summary(row: Mapping[str, Any]) -> CommunicationRecipientSummary:
    return CommunicationRecipientSummary(
        communication_recipient_id=str(row["communication_recipient_id"]),
        recipient_resolution_id=str(row["recipient_resolution_id"]),
        communication_intent_id=str(row["communication_intent_id"]),
        subject_id=str(row["subject_id"]),
        recipient_role=str(row["recipient_role"]),
        recipient_state=str(row["recipient_state"]),
        resolution_reason=str(row["resolution_reason"]),
        exclusion_reason=row.get("exclusion_reason"),
        source_authority=str(row["source_authority"]),
        evidence_refs=dict(row.get("evidence_refs") or {}),
        source_snapshot=dict(row.get("source_snapshot") or {}),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _resolution_summary(
    row: Mapping[str, Any],
    recipients: Sequence[Mapping[str, Any]],
) -> RecipientResolutionSummary:
    return RecipientResolutionSummary(
        recipient_resolution_id=str(row["recipient_resolution_id"]),
        communication_intent_id=str(row["communication_intent_id"]),
        communication_campaign_id=row.get("communication_campaign_id"),
        source_kind=str(row["source_kind"]),
        source_refs=dict(row.get("source_refs") or {}),
        source_fingerprint=str(row["source_fingerprint"]),
        resolution_status=str(row["resolution_status"]),
        recipient_count=int(row["recipient_count"]),
        excluded_recipient_count=int(row["excluded_recipient_count"]),
        request_id=str(row["request_id"]),
        request_fingerprint=str(row["request_fingerprint"]),
        resolution_metadata=dict(row.get("resolution_metadata") or {}),
        failure_code=row.get("failure_code"),
        failure_detail=row.get("failure_detail"),
        resolved_by_subject_id=row.get("resolved_by_subject_id"),
        resolved_at=row["resolved_at"],
        stale_at=row.get("stale_at"),
        failed_at=row.get("failed_at"),
        superseded_at=row.get("superseded_at"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        recipients=tuple(_recipient_summary(recipient) for recipient in recipients),
    )


def _emit_resolution_event(
    *,
    event_type: str,
    result: str,
    communication_intent_id: str | None = None,
    communication_campaign_id: str | None = None,
    source_kind: str | None = None,
    recipient_count: int | None = None,
) -> None:
    logger.info(
        "communication_recipient_resolution_%s",
        event_type,
        extra={
            "communication_recipient_resolution": {
                "event_type": event_type,
                "result": result,
                "communication_intent_id": communication_intent_id,
                "communication_campaign_id": communication_campaign_id,
                "source_kind": source_kind,
                "recipient_count": recipient_count,
                "authority_phase": AUTHORITY_PHASE,
                "channel_routing": False,
                "delivery": False,
                "delivery_evidence": False,
                "history": False,
                "recovery": False,
                "provider_authority": False,
                "frontend_authority": False,
            }
        },
    )


def _input_recipient_to_candidate(recipient: Any) -> dict[str, Any]:
    payload = recipient.model_dump(mode="json")
    return {
        "subject_id": payload["subject_id"],
        "recipient_role": payload["recipient_role"],
        "recipient_state": payload["recipient_state"],
        "resolution_reason": payload["resolution_reason"],
        "exclusion_reason": payload.get("exclusion_reason"),
        "source_authority": payload["source_authority"],
        "evidence_refs": dict(payload.get("evidence_refs") or {}),
        "source_snapshot": dict(payload.get("source_snapshot") or {}),
    }


def _row_to_candidate(
    row: Mapping[str, Any],
    *,
    source_kind: str,
    default_reason: str,
) -> dict[str, Any]:
    return {
        "subject_id": str(row["subject_id"]),
        "recipient_role": str(row.get("recipient_role") or "learner"),
        "recipient_state": str(row.get("recipient_state") or "active"),
        "resolution_reason": str(row.get("resolution_reason") or default_reason),
        "exclusion_reason": row.get("exclusion_reason"),
        "source_authority": str(row.get("source_authority") or source_kind),
        "evidence_refs": {
            "source_kind": source_kind,
            **dict(row.get("evidence_refs") or {}),
        },
        "source_snapshot": dict(row.get("source_snapshot") or {}),
    }


def _dedupe_recipients(recipients: Sequence[dict[str, Any]]) -> tuple[dict[str, Any], ...]:
    def state_rank(recipient: Mapping[str, Any]) -> int:
        return 0 if recipient.get("recipient_state") == "active" else 1

    deduped: dict[tuple[str, str], dict[str, Any]] = {}
    for recipient in sorted(
        recipients,
        key=lambda item: (
            str(item["subject_id"]),
            str(item["recipient_role"]),
            state_rank(item),
            str(item["source_authority"]),
        ),
    ):
        key = (str(recipient["subject_id"]), str(recipient["recipient_role"]))
        if key in deduped:
            continue
        deduped[key] = {
            "subject_id": str(UUID(str(recipient["subject_id"]))),
            "recipient_role": str(recipient["recipient_role"]),
            "recipient_state": str(recipient["recipient_state"]),
            "resolution_reason": str(recipient["resolution_reason"]),
            "exclusion_reason": recipient.get("exclusion_reason"),
            "source_authority": str(recipient["source_authority"]),
            "evidence_refs": _jsonable(dict(recipient.get("evidence_refs") or {})),
            "source_snapshot": _jsonable(dict(recipient.get("source_snapshot") or {})),
        }
    return tuple(
        deduped[key]
        for key in sorted(deduped, key=lambda item: (item[0], item[1]))
    )


def _require_uuid_ref(
    source_refs: Mapping[str, Any],
    key: str,
) -> str:
    raw = source_refs.get(key)
    if raw is None:
        raise RecipientResolutionValidationError(
            f"recipient_resolution_{key}_missing"
        )
    return str(UUID(str(raw)))


async def _resolve_explicit_users(
    payload: RecipientResolutionRequest,
    *,
    conn: Any,
) -> tuple[dict[str, Any], ...]:
    if payload.explicit_recipients:
        return tuple(
            _input_recipient_to_candidate(recipient)
            for recipient in payload.explicit_recipients
        )
    subject_ids = _uuid_tuple(payload.source_refs.get("subject_ids"))
    if not subject_ids:
        raise RecipientResolutionValidationError(
            "recipient_resolution_explicit_subjects_missing"
        )
    rows = await recipient_repo.list_explicit_user_recipients(
        subject_ids=subject_ids,
        conn=conn,
    )
    return tuple(
        _row_to_candidate(row, source_kind=payload.source_kind, default_reason="explicit_user")
        for row in rows
    )


async def _resolve_teacher_selected_users(
    payload: RecipientResolutionRequest,
    *,
    conn: Any,
) -> tuple[dict[str, Any], ...]:
    if payload.explicit_recipients:
        return tuple(
            _input_recipient_to_candidate(recipient)
            for recipient in payload.explicit_recipients
        )
    teacher_subject_id = _require_uuid_ref(payload.source_refs, "teacher_subject_id")
    subject_ids = _uuid_tuple(payload.source_refs.get("subject_ids"))
    if not subject_ids:
        raise RecipientResolutionValidationError(
            "recipient_resolution_teacher_selection_missing"
        )
    rows = await recipient_repo.list_teacher_selected_user_recipients(
        teacher_subject_id=teacher_subject_id,
        subject_ids=subject_ids,
        conn=conn,
    )
    return tuple(
        _row_to_candidate(
            row,
            source_kind=payload.source_kind,
            default_reason="teacher_selected_user",
        )
        for row in rows
    )


async def _resolve_gathering_audience(
    payload: RecipientResolutionRequest,
    *,
    conn: Any,
) -> tuple[dict[str, Any], ...]:
    gathering_id = _require_uuid_ref(payload.source_refs, "gathering_id")
    rows = await recipient_repo.list_gathering_audience_recipients(
        gathering_id=gathering_id,
        conn=conn,
    )
    return tuple(
        _row_to_candidate(
            row,
            source_kind=payload.source_kind,
            default_reason="gathering_audience",
        )
        for row in rows
    )


async def _resolve_audience_resolution_output(
    payload: RecipientResolutionRequest,
    *,
    conn: Any,
) -> tuple[dict[str, Any], ...]:
    audience_resolution_id = _require_uuid_ref(
        payload.source_refs,
        "audience_resolution_id",
    )
    rows = await recipient_repo.list_audience_resolution_recipients(
        audience_resolution_id=audience_resolution_id,
        conn=conn,
    )
    return tuple(
        _row_to_candidate(
            row,
            source_kind=payload.source_kind,
            default_reason="audience_resolution_output",
        )
        for row in rows
    )


async def _resolve_membership_cohort(
    payload: RecipientResolutionRequest,
    *,
    conn: Any,
) -> tuple[dict[str, Any], ...]:
    statuses = _string_tuple(payload.source_refs.get("membership_statuses")) or ("active",)
    rows = await recipient_repo.list_membership_cohort_recipients(
        membership_statuses=statuses,
        conn=conn,
    )
    return tuple(
        _row_to_candidate(
            row,
            source_kind=payload.source_kind,
            default_reason="membership_cohort",
        )
        for row in rows
    )


async def _resolve_course_enrollment(
    payload: RecipientResolutionRequest,
    *,
    conn: Any,
) -> tuple[dict[str, Any], ...]:
    course_ids = _uuid_tuple(payload.source_refs.get("course_ids"))
    if not course_ids:
        raise RecipientResolutionValidationError(
            "recipient_resolution_course_ids_missing"
        )
    rows = await recipient_repo.list_course_enrollment_recipients(
        course_ids=course_ids,
        conn=conn,
    )
    return tuple(
        _row_to_candidate(
            row,
            source_kind=payload.source_kind,
            default_reason="course_enrollment",
        )
        for row in rows
    )


async def _resolve_course_family(
    payload: RecipientResolutionRequest,
    *,
    conn: Any,
) -> tuple[dict[str, Any], ...]:
    course_family_ids = _uuid_tuple(payload.source_refs.get("course_family_ids"))
    if not course_family_ids:
        raise RecipientResolutionValidationError(
            "recipient_resolution_course_family_ids_missing"
        )
    rows = await recipient_repo.list_course_family_recipients(
        course_family_ids=course_family_ids,
        conn=conn,
    )
    return tuple(
        _row_to_candidate(
            row,
            source_kind=payload.source_kind,
            default_reason="course_family_enrollment",
        )
        for row in rows
    )


async def _resolve_classroom(
    payload: RecipientResolutionRequest,
    *,
    conn: Any,
) -> tuple[dict[str, Any], ...]:
    classroom_ids = _uuid_tuple(payload.source_refs.get("classroom_ids"))
    if not classroom_ids:
        raise RecipientResolutionValidationError(
            "recipient_resolution_classroom_ids_missing"
        )
    rows = await recipient_repo.list_classroom_recipients(
        classroom_ids=classroom_ids,
        conn=conn,
    )
    return tuple(
        _row_to_candidate(
            row,
            source_kind=payload.source_kind,
            default_reason="classroom_enrollment",
        )
        for row in rows
    )


async def _resolve_future_source(
    payload: RecipientResolutionRequest,
    *,
    conn: Any,
) -> tuple[dict[str, Any], ...]:
    _ = conn
    raise RecipientResolutionValidationError(
        f"recipient_resolution_source_not_implemented:{payload.source_kind}"
    )


_SOURCE_RESOLVERS = {
    "explicit_users": _resolve_explicit_users,
    "teacher_selected_users": _resolve_teacher_selected_users,
    "gathering_audience": _resolve_gathering_audience,
    "audience_resolution_output": _resolve_audience_resolution_output,
    "membership_cohort": _resolve_membership_cohort,
    "course_enrollment": _resolve_course_enrollment,
    "course_family": _resolve_course_family,
    "classroom": _resolve_classroom,
    "future_marketplace_audience": _resolve_future_source,
    "future_community_audience": _resolve_future_source,
    "ai_generated_group": _resolve_future_source,
}


async def _resolve_candidates(
    payload: RecipientResolutionRequest,
    *,
    conn: Any,
) -> tuple[dict[str, Any], ...]:
    resolver = _SOURCE_RESOLVERS.get(payload.source_kind)
    if resolver is None:
        raise RecipientResolutionValidationError(
            f"recipient_resolution_source_unknown:{payload.source_kind}"
        )
    return _dedupe_recipients(await resolver(payload, conn=conn))


def _event_type(status: str) -> str:
    if status == "current":
        return "resolution_completed"
    if status == "blocked":
        return "resolution_blocked"
    return "resolution_failed"


async def resolve_recipients_in_transaction(
    payload: RecipientResolutionRequest,
    *,
    conn: Any,
) -> RecipientResolutionMutationResponse:
    source_fingerprint = _source_fingerprint(payload)
    request_fingerprint = _request_fingerprint(payload)

    intent = await intent_repo.get_intent_by_id_for_update(
        communication_intent_id=payload.communication_intent_id,
        conn=conn,
    )
    if intent is None:
        raise RecipientResolutionValidationError("communication_intent_not_found")

    if payload.communication_campaign_id is not None:
        campaign = await campaign_repo.get_campaign_by_id_for_update(
            communication_campaign_id=payload.communication_campaign_id,
            conn=conn,
        )
        if campaign is None:
            raise RecipientResolutionValidationError("communication_campaign_not_found")

    existing = await recipient_repo.get_resolution_by_intent_for_update(
        communication_intent_id=payload.communication_intent_id,
        conn=conn,
    )
    existing_event = await recipient_repo.get_event_by_request_id(
        communication_intent_id=payload.communication_intent_id,
        request_id=payload.request_id,
        conn=conn,
    )
    if existing_event is not None:
        if str(existing_event["request_fingerprint"]) != request_fingerprint:
            raise RecipientResolutionConflictError(
                "recipient_resolution_request_conflict"
            )
        if existing is not None:
            rows = await recipient_repo.list_recipients_for_resolution(
                recipient_resolution_id=str(existing["recipient_resolution_id"]),
                conn=conn,
            )
            return RecipientResolutionMutationResponse(
                recipient_resolution=_resolution_summary(existing, rows)
            )

    if existing is not None and str(existing["request_fingerprint"]) == request_fingerprint:
        rows = await recipient_repo.list_recipients_for_resolution(
            recipient_resolution_id=str(existing["recipient_resolution_id"]),
            conn=conn,
        )
        return RecipientResolutionMutationResponse(
            recipient_resolution=_resolution_summary(existing, rows)
        )

    candidates = await _resolve_candidates(payload, conn=conn)
    active_count = sum(1 for candidate in candidates if candidate["recipient_state"] == "active")
    excluded_count = sum(
        1 for candidate in candidates if candidate["recipient_state"] == "excluded"
    )
    previous_status = str(existing["resolution_status"]) if existing is not None else None
    resolution = await recipient_repo.upsert_resolution(
        communication_intent_id=payload.communication_intent_id,
        communication_campaign_id=payload.communication_campaign_id,
        source_kind=payload.source_kind,
        source_refs=_jsonable(payload.source_refs),
        source_fingerprint=source_fingerprint,
        resolution_status="current",
        recipient_count=active_count,
        excluded_recipient_count=excluded_count,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        resolution_metadata={
            **_jsonable(payload.resolution_metadata),
            "authority_phase": AUTHORITY_PHASE,
            "source_kind": payload.source_kind,
            "future_source_plug_in_ready": payload.source_kind in _FUTURE_SOURCE_KINDS,
            "channel_routing": False,
            "delivery": False,
            "provider_authority": False,
            "frontend_authority": False,
        },
        failure_code=None,
        failure_detail=None,
        resolved_by_subject_id=payload.resolved_by_subject_id,
        conn=conn,
    )
    recipient_rows = await recipient_repo.replace_recipients(
        recipient_resolution_id=str(resolution["recipient_resolution_id"]),
        communication_intent_id=payload.communication_intent_id,
        recipients=candidates,
        conn=conn,
    )
    await recipient_repo.append_resolution_event(
        recipient_resolution_id=str(resolution["recipient_resolution_id"]),
        communication_intent_id=payload.communication_intent_id,
        communication_campaign_id=payload.communication_campaign_id,
        event_type=_event_type("current"),
        previous_resolution_status=previous_status,
        next_resolution_status="current",
        actor_subject_id=payload.resolved_by_subject_id,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        source_fingerprint=source_fingerprint,
        audit_metadata=_audit_metadata(),
        conn=conn,
    )
    return RecipientResolutionMutationResponse(
        recipient_resolution=_resolution_summary(resolution, recipient_rows)
    )


async def resolve_recipients(
    payload: RecipientResolutionRequest,
) -> RecipientResolutionMutationResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await resolve_recipients_in_transaction(payload, conn=conn)
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_resolution_event(
        event_type="resolved",
        result="accepted",
        communication_intent_id=response.recipient_resolution.communication_intent_id,
        communication_campaign_id=response.recipient_resolution.communication_campaign_id,
        source_kind=response.recipient_resolution.source_kind,
        recipient_count=response.recipient_resolution.recipient_count,
    )
    return response


async def read_recipient_resolution(
    communication_intent_id: str,
) -> RecipientResolutionResponse:
    resolution = await recipient_repo.get_resolution_by_intent(
        communication_intent_id=communication_intent_id
    )
    if resolution is None:
        raise RecipientResolutionNotFoundError("recipient_resolution_not_found")
    recipients = await recipient_repo.list_recipients_for_resolution(
        recipient_resolution_id=str(resolution["recipient_resolution_id"])
    )
    return RecipientResolutionResponse(
        recipient_resolution=_resolution_summary(resolution, recipients)
    )


def read_recipient_resolution_capabilities() -> (
    RecipientResolutionCapabilityClassification
):
    return RecipientResolutionCapabilityClassification()
