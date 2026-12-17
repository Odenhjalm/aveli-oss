from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import logging
from typing import Any, Mapping

from .. import schemas
from ..db import pool
from ..repositories import classroom_notification_intents as notification_intent_repo
from ..schemas.communication_source_product import (
    CommunicationSourceProductRecipient,
    CommunicationSourceProductRequest,
)
from . import communication_source_product_service, notification_service


logger = logging.getLogger(__name__)

NOTIFICATION_TYPE = "classroom_teacher_intent"
RATE_LIMIT_WINDOW_SECONDS = 10 * 60
RATE_LIMIT_MAX_QUEUEABLE_INTENTS = 3
ALLOWED_INTENTS: tuple[schemas.StudioClassroomNotificationIntentType, ...] = (
    "teacher_board_published",
    "live_starts_soon",
    "live_starts_now",
    "course_material_published",
    "replay_published",
    "important_announcement",
    "manual_message",
)


class NotificationIntentError(RuntimeError):
    pass


class NotificationIntentNotFoundError(NotificationIntentError):
    pass


class NotificationIntentForbiddenError(NotificationIntentError):
    pass


class NotificationIntentConflictError(NotificationIntentError):
    pass


class NotificationIntentUnavailableError(NotificationIntentError):
    pass


@dataclass(frozen=True, slots=True)
class _SourceDecision:
    queueable: bool
    source_entity_type: str | None
    reason_code: str | None


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _teacher_allowed(evaluation: Any) -> bool:
    return (
        evaluation.access.allowed
        and evaluation.access.role == "teacher"
        and evaluation.access.authority_source
        == "teacher_rights_course_family_ownership"
    )


def _title_for_intent(
    intent_type: schemas.StudioClassroomNotificationIntentType,
) -> str:
    return {
        "teacher_board_published": "Nytt från läraren",
        "live_starts_soon": "Live startar snart",
        "live_starts_now": "Live startar nu",
        "course_material_published": "Nytt klassrumsmaterial",
        "replay_published": "Ny återblick finns",
        "important_announcement": "Viktigt i klassrummet",
        "manual_message": "Meddelande från klassrummet",
    }[intent_type]


def _default_message_for_intent(
    intent_type: schemas.StudioClassroomNotificationIntentType,
) -> str | None:
    return {
        "teacher_board_published": "Din lärare har uppdaterat klassrummets vägledning.",
        "live_starts_soon": "Klassrummets live-samling närmar sig.",
        "live_starts_now": "Klassrummets live-samling startar nu.",
        "course_material_published": "Din lärare har lagt till material i klassrummet.",
        "replay_published": "En återblick från klassrummet är tillgänglig.",
        "important_announcement": None,
        "manual_message": None,
    }[intent_type]


def _message_for_payload(
    payload: schemas.StudioClassroomNotificationIntentRequest,
) -> str | None:
    message = _normalize_text(payload.message)
    if message:
        return message
    return _default_message_for_intent(payload.intent_type)


def _route_path(classroom_id: str) -> str:
    return f"/classrooms/{classroom_id}"


def _request_fingerprint(
    payload: schemas.StudioClassroomNotificationIntentRequest,
) -> str:
    material = {
        "intent_type": payload.intent_type,
        "message": _message_for_payload(payload),
        "source_entity_id": str(payload.source_entity_id)
        if payload.source_entity_id
        else None,
    }
    encoded = json.dumps(material, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _dedup_key(
    *,
    classroom_id: str,
    teacher_id: str,
    request_id: str,
) -> str:
    material = f"{classroom_id}:{teacher_id}:{request_id}"
    return f"classroom-notification-intent:{hashlib.sha256(material.encode('utf-8')).hexdigest()}"


def _intent_item_from_row(
    row: Mapping[str, Any],
) -> schemas.StudioClassroomNotificationIntentItem:
    audit_metadata = dict(row.get("audit_metadata") or {})
    communication_projection_ids = tuple(
        str(value)
        for value in audit_metadata.get("communication_projection_ids", ())
        if value
    )
    return schemas.StudioClassroomNotificationIntentItem(
        intent_id=row["intent_id"],
        classroom_id=row["classroom_id"],
        intent_type=row["intent_type"],
        status=row["intent_status"],
        title=str(row.get("title") or ""),
        message=row.get("message"),
        audience_count=int(row.get("audience_count") or 0),
        notification_count=int(row.get("notification_count") or 0),
        delivery_count=int(row.get("delivery_count") or 0),
        communication_intent_id=audit_metadata.get("communication_intent_id"),
        communication_projection_count=int(
            audit_metadata.get("communication_projection_count") or 0
        ),
        communication_projection_ids=communication_projection_ids,
        reason_code=row.get("reason_code"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _projection_from_rows(
    rows: list[Mapping[str, Any]],
) -> schemas.StudioClassroomNotificationIntentProjection:
    items = [_intent_item_from_row(row) for row in rows]
    if not items:
        return schemas.StudioClassroomNotificationIntentProjection(
            state="empty",
            reason_code="classroom.notifications.empty",
            items=[],
            allowed_intents=list(ALLOWED_INTENTS),
        )
    return schemas.StudioClassroomNotificationIntentProjection(
        state="available",
        reason_code="classroom.notifications.available",
        items=items,
        allowed_intents=list(ALLOWED_INTENTS),
    )


def _emit_notification_intent_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None = None,
    teacher_id: str | None = None,
    intent_id: str | None = None,
    intent_type: str | None = None,
    status: str | None = None,
    reason_code: str | None = None,
    audience_count: int | None = None,
    notification_count: int | None = None,
    delivery_count: int | None = None,
) -> None:
    logger.info(
        "teacher_classroom_notification_intent_%s",
        event_type,
        extra={
            "teacher_classroom_notification_intent": {
                "event_type": event_type,
                "result": result,
                "classroom_id": classroom_id,
                "teacher_id": teacher_id,
                "intent_id": intent_id,
                "intent_type": intent_type,
                "status": status,
                "reason_code": reason_code,
                "audience_count": audience_count,
                "notification_count": notification_count,
                "delivery_count": delivery_count,
                "recipient_ids_logged": False,
                "delivery_channel_logged": False,
                "push_provider_logged": False,
                "device_identifier_logged": False,
                "queue_internal_logged": False,
                "worker_internal_logged": False,
                "conversation_mutation": False,
                "teacher_board_mutation": False,
                "live_mutation": False,
                "replay_mutation": False,
                "course_material_mutation": False,
                "frontend_authority": False,
            }
        },
    )


def _communication_category_for_intent(
    intent_type: schemas.StudioClassroomNotificationIntentType,
) -> str:
    if intent_type in {"live_starts_soon", "live_starts_now", "replay_published"}:
        return "gathering_event"
    if intent_type == "course_material_published":
        return "learning_access"
    return "teacher_message"


def _priority_ref_for_intent(
    intent_type: schemas.StudioClassroomNotificationIntentType,
) -> str:
    if intent_type in {"live_starts_now", "important_announcement"}:
        return "high"
    return "normal"


def _source_product_communication_payload(
    *,
    classroom_id: str,
    teacher_id: str,
    intent: Mapping[str, Any],
    payload: schemas.StudioClassroomNotificationIntentRequest,
    audience_ids: list[str],
    title: str,
    message: str | None,
    source: _SourceDecision,
    request_id: str,
) -> CommunicationSourceProductRequest:
    return CommunicationSourceProductRequest(
        request_id=f"{request_id}.communication",
        source_product_type="teacher_classroom_notification",
        source_product_id=str(intent["intent_id"]),
        source_reference={
            "classroom_id": classroom_id,
            "classroom_notification_intent_id": str(intent["intent_id"]),
            "intent_type": payload.intent_type,
            "source_entity_type": source.source_entity_type,
            "source_entity_id": str(payload.source_entity_id)
            if payload.source_entity_id
            else None,
        },
        intent_category=_communication_category_for_intent(payload.intent_type),
        intent_purpose=message or title,
        priority_ref=_priority_ref_for_intent(payload.intent_type),
        policy_ref="delivery_policy_ref.durable_availability",
        template_family_ref="surface_summary",
        recipients=tuple(
            CommunicationSourceProductRecipient(
                subject_id=audience_id,
                recipient_role="learner",
                recipient_state="active",
                resolution_reason="classroom_notification_audience",
                source_authority="teacher_classroom_notification_intent",
                evidence_refs={
                    "classroom_id": classroom_id,
                    "classroom_notification_intent_id": str(intent["intent_id"]),
                },
                source_snapshot={
                    "classroom_id": classroom_id,
                    "intent_type": payload.intent_type,
                },
            )
            for audience_id in audience_ids
        ),
        channel_policy_ref="product_surface_policy",
        routing_strategy="surface_first",
        allowed_channels=("teacher_classroom",),
        preferred_channels=("teacher_classroom",),
        projection_surface_ref="teacher_classroom",
        projection_context_ref=f"teacher_classroom.{classroom_id}",
        projection_reason="teacher_classroom.notification",
        source_product_metadata={
            "authority_phase": "CP.14",
            "source_product_boundary": True,
            "legacy_notification_compatibility": True,
        },
        actor_subject_id=teacher_id,
    )


async def _require_teacher_classroom_access(
    classroom_id: str,
    *,
    teacher_id: str,
) -> Any:
    from . import classroom_projection_service

    evaluation = await classroom_projection_service.read_classroom_access(
        classroom_id,
        user_id=teacher_id,
        subject_role="teacher",
        app_entry_allowed=True,
    )
    if evaluation is None:
        raise NotificationIntentNotFoundError("classroom_not_found")
    allowed = _teacher_allowed(evaluation)
    _emit_notification_intent_event(
        event_type="teacher_authority_evaluated",
        result="accepted" if allowed else "denied",
        classroom_id=str(evaluation.classroom["id"]),
        teacher_id=teacher_id,
        reason_code=evaluation.access.reason_code,
    )
    if not allowed:
        raise NotificationIntentForbiddenError("teacher_classroom_forbidden")
    return evaluation


async def _source_decision(
    *,
    classroom_id: str,
    teacher_id: str,
    payload: schemas.StudioClassroomNotificationIntentRequest,
) -> _SourceDecision:
    if payload.intent_type == "teacher_board_published":
        from . import classroom_teacher_board_service

        projection = await classroom_teacher_board_service.read_teacher_board_for_subject(
            classroom_id,
            user_id=teacher_id,
            subject_role="teacher",
        )
        if projection is not None and projection.state == "published":
            return _SourceDecision(True, "teacher_board", None)
        return _SourceDecision(False, "teacher_board", "teacher_board_not_published")

    if payload.intent_type in {"live_starts_soon", "live_starts_now"}:
        from . import classroom_live_projection_service

        projection = (
            await classroom_live_projection_service.read_live_state_for_subject(
                classroom_id,
                user_id=teacher_id,
                subject_role="teacher",
            )
        )
        if projection is None:
            return _SourceDecision(False, "live", "live_not_available")
        eligible_states = (
            {"scheduled", "preparing", "opening"}
            if payload.intent_type == "live_starts_soon"
            else {"opening", "live"}
        )
        if projection.state in eligible_states:
            return _SourceDecision(True, "live", None)
        return _SourceDecision(False, "live", f"live_state_{projection.state}")

    if payload.intent_type == "course_material_published":
        from . import classroom_course_material_service

        projection = (
            await classroom_course_material_service.read_teacher_course_material_projection(
                classroom_id,
                teacher_id=teacher_id,
            )
        )
        if projection.state == "available" and projection.items:
            return _SourceDecision(True, "course_material", None)
        return _SourceDecision(
            False,
            "course_material",
            "course_material_not_available",
        )

    if payload.intent_type == "replay_published":
        from . import classroom_replay_service

        response = await classroom_replay_service.read_teacher_replay_projection(
            classroom_id,
            teacher_id=teacher_id,
        )
        if any(item.publication_status == "published" for item in response.replay.items):
            return _SourceDecision(True, "replay", None)
        return _SourceDecision(False, "replay", "replay_not_published")

    if payload.intent_type in {"important_announcement", "manual_message"}:
        if not _normalize_text(payload.message):
            return _SourceDecision(False, "manual", "message_required")
        return _SourceDecision(True, "manual", None)

    return _SourceDecision(False, None, "unsupported_notification_intent")


async def read_notification_intents(
    classroom_id: str,
    *,
    teacher_id: str,
) -> schemas.StudioClassroomNotificationIntentResponse:
    evaluation = await _require_teacher_classroom_access(
        classroom_id,
        teacher_id=teacher_id,
    )
    resolved_classroom_id = str(evaluation.classroom["id"])
    _emit_notification_intent_event(
        event_type="status_projected",
        result="started",
        classroom_id=resolved_classroom_id,
        teacher_id=teacher_id,
    )
    rows = await notification_intent_repo.list_intents_for_classroom(
        classroom_id=resolved_classroom_id,
    )
    projection = _projection_from_rows(rows)
    _emit_notification_intent_event(
        event_type="status_projected",
        result=projection.state,
        classroom_id=resolved_classroom_id,
        teacher_id=teacher_id,
        notification_count=len(projection.items),
    )
    return schemas.StudioClassroomNotificationIntentResponse(
        notifications=projection
    )


async def submit_notification_intent(
    classroom_id: str,
    payload: schemas.StudioClassroomNotificationIntentRequest,
    *,
    teacher_id: str,
) -> schemas.StudioClassroomNotificationIntentResponse:
    evaluation = await _require_teacher_classroom_access(
        classroom_id,
        teacher_id=teacher_id,
    )
    resolved_classroom_id = str(evaluation.classroom["id"])
    normalized_request_id = _normalize_text(payload.request_id)
    fingerprint = _request_fingerprint(payload)
    dedup_key = _dedup_key(
        classroom_id=resolved_classroom_id,
        teacher_id=teacher_id,
        request_id=normalized_request_id,
    )
    source = await _source_decision(
        classroom_id=resolved_classroom_id,
        teacher_id=teacher_id,
        payload=payload,
    )
    title = _title_for_intent(payload.intent_type)
    message = _message_for_payload(payload)
    rate_limit_key = f"classroom:{resolved_classroom_id}:teacher:{teacher_id}"
    reason_code = source.reason_code

    _emit_notification_intent_event(
        event_type="teacher_intent_received",
        result="accepted",
        classroom_id=resolved_classroom_id,
        teacher_id=teacher_id,
        intent_type=payload.intent_type,
        reason_code=reason_code,
    )

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            existing = await notification_intent_repo.get_intent_by_request_id(
                classroom_id=resolved_classroom_id,
                teacher_subject_id=teacher_id,
                request_id=normalized_request_id,
                conn=conn,
            )
            if existing is not None:
                if existing.get("request_fingerprint") != fingerprint:
                    raise NotificationIntentConflictError(
                        "notification_intent_request_conflict"
                    )
                await conn.commit()
                projection_rows = (
                    await notification_intent_repo.list_intents_for_classroom(
                        classroom_id=resolved_classroom_id
                    )
                )
                projection = _projection_from_rows(projection_rows)
                return schemas.StudioClassroomNotificationIntentResponse(
                    notifications=projection,
                    intent=_intent_item_from_row(existing),
                )

            audience_ids = await notification_intent_repo.list_classroom_notification_audience(
                classroom_id=resolved_classroom_id,
                conn=conn,
            )
            if not audience_ids:
                source = _SourceDecision(
                    False,
                    source.source_entity_type,
                    source.reason_code or "notification_audience_empty",
                )

            rate_limit_status: str = "not_limited"
            if source.queueable:
                recent_intent_count = (
                    await notification_intent_repo.count_recent_queueable_intents(
                        classroom_id=resolved_classroom_id,
                        teacher_subject_id=teacher_id,
                        window_seconds=RATE_LIMIT_WINDOW_SECONDS,
                        conn=conn,
                    )
                )
                if recent_intent_count >= RATE_LIMIT_MAX_QUEUEABLE_INTENTS:
                    rate_limit_status = "limited"
                    source = _SourceDecision(
                        False,
                        source.source_entity_type,
                        "notification_rate_limited",
                    )

            intent_status: schemas.StudioClassroomNotificationIntentStatus = (
                "pending" if source.queueable else "unavailable"
            )
            intent = await notification_intent_repo.create_intent(
                classroom_id=resolved_classroom_id,
                teacher_subject_id=teacher_id,
                intent_type=payload.intent_type,
                intent_status=intent_status,
                title=title,
                message=message,
                source_entity_type=source.source_entity_type,
                source_entity_id=str(payload.source_entity_id)
                if payload.source_entity_id
                else None,
                request_id=normalized_request_id,
                request_fingerprint=fingerprint,
                dedup_key=dedup_key,
                audience_count=len(audience_ids),
                notification_count=0,
                delivery_count=0,
                preference_evaluation_status="not_evaluated",
                rate_limit_key=rate_limit_key,
                rate_limit_status=rate_limit_status,
                reason_code=source.reason_code,
                audit_metadata={
                    "authority": "teacher_classroom_notification_intent",
                    "delivery_owner": "notification_authority",
                    "preferences_owner": "notification_preference_authority",
                    "recipient_ids_logged": False,
                    "rate_limit_window_seconds": RATE_LIMIT_WINDOW_SECONDS,
                    "rate_limit_max_queueable_intents": RATE_LIMIT_MAX_QUEUEABLE_INTENTS,
                },
                conn=conn,
            )
            await notification_intent_repo.append_intent_event(
                intent_id=str(intent["intent_id"]),
                classroom_id=resolved_classroom_id,
                event_type="candidate_created"
                if source.queueable
                else "candidate_rejected",
                previous_status=None,
                next_status=intent_status,
                actor_subject_id=teacher_id,
                reason_code=source.reason_code,
                request_id=normalized_request_id,
                audit_metadata={"intent_type": payload.intent_type},
                conn=conn,
            )

            notification_count = 0
            delivery_count = 0
            communication_projection_ids: tuple[str, ...] = ()
            communication_intent_id: str | None = None
            if source.queueable:
                communication = (
                    await communication_source_product_service.create_source_product_communication_in_transaction(
                        _source_product_communication_payload(
                            classroom_id=resolved_classroom_id,
                            teacher_id=teacher_id,
                            intent=intent,
                            payload=payload,
                            audience_ids=audience_ids,
                            title=title,
                            message=message,
                            source=source,
                            request_id=normalized_request_id,
                        ),
                        conn=conn,
                    )
                ).communication
                communication_projection_ids = communication.communication_projection_ids
                communication_intent_id = communication.communication_intent_id
                for audience_id in audience_ids:
                    result = await notification_service.create_notification(
                        audience_id,
                        NOTIFICATION_TYPE,
                        {
                            "classroom_id": resolved_classroom_id,
                            "intent_id": intent["intent_id"],
                            "intent_type": payload.intent_type,
                            "title": title,
                            "body": message,
                            "route_path": _route_path(resolved_classroom_id),
                        },
                        f"{dedup_key}:recipient:{audience_id}",
                        conn=conn,
                    )
                    if result.created:
                        notification_count += 1
                        delivery_count += result.delivery_count

                intent_status = "queued"
                intent = await notification_intent_repo.update_intent_status(
                    intent_id=str(intent["intent_id"]),
                    classroom_id=resolved_classroom_id,
                    intent_status=intent_status,
                    audience_count=len(audience_ids),
                    notification_count=notification_count,
                    delivery_count=delivery_count,
                    preference_evaluation_status="evaluated",
                    rate_limit_status="not_limited",
                    reason_code=None,
                    audit_metadata={
                        "communication_intent_id": communication_intent_id,
                        "communication_projection_count": len(
                            communication_projection_ids
                        ),
                        "communication_projection_ids": list(
                            communication_projection_ids
                        ),
                        "communication_projection_authority": True,
                        "source_product_communication_boundary": True,
                        "notification_authority_handoff": True,
                        "legacy_notification_compatibility": True,
                        "teacher_selected_channel": False,
                        "teacher_selected_recipients": False,
                    },
                    conn=conn,
                )
                await notification_intent_repo.append_intent_event(
                    intent_id=str(intent["intent_id"]),
                    classroom_id=resolved_classroom_id,
                    event_type="candidate_queued",
                    previous_status="pending",
                    next_status="queued",
                    actor_subject_id=teacher_id,
                    reason_code=None,
                    request_id=None,
                    audit_metadata={
                        "communication_intent_id": communication_intent_id,
                        "communication_projection_count": len(
                            communication_projection_ids
                        ),
                        "notification_count": notification_count,
                        "delivery_count": delivery_count,
                        "source_product_communication_boundary": True,
                    },
                    conn=conn,
                )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    rows = await notification_intent_repo.list_intents_for_classroom(
        classroom_id=resolved_classroom_id,
    )
    projection = _projection_from_rows(rows)
    item = _intent_item_from_row(intent)
    _emit_notification_intent_event(
        event_type="candidate_queued" if item.status == "queued" else "candidate_rejected",
        result=item.status,
        classroom_id=resolved_classroom_id,
        teacher_id=teacher_id,
        intent_id=str(item.intent_id),
        intent_type=item.intent_type,
        status=item.status,
        reason_code=item.reason_code,
        audience_count=item.audience_count,
        notification_count=item.notification_count,
        delivery_count=item.delivery_count,
    )
    return schemas.StudioClassroomNotificationIntentResponse(
        notifications=projection,
        intent=item,
    )


async def cancel_notification_intent(
    classroom_id: str,
    intent_id: str,
    payload: schemas.StudioClassroomNotificationIntentCancelRequest,
    *,
    teacher_id: str,
) -> schemas.StudioClassroomNotificationIntentResponse:
    evaluation = await _require_teacher_classroom_access(
        classroom_id,
        teacher_id=teacher_id,
    )
    resolved_classroom_id = str(evaluation.classroom["id"])
    normalized_request_id = _normalize_text(payload.request_id)

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            intent = await notification_intent_repo.get_intent_for_update(
                classroom_id=resolved_classroom_id,
                intent_id=intent_id,
                conn=conn,
            )
            if intent is None:
                raise NotificationIntentNotFoundError("notification_intent_not_found")
            if _normalize_text(intent.get("teacher_subject_id")) != teacher_id:
                raise NotificationIntentForbiddenError("teacher_classroom_forbidden")
            previous_status = str(intent.get("intent_status") or "")
            if previous_status in {"delivered", "cancelled", "unavailable"}:
                raise NotificationIntentConflictError(
                    "notification_intent_not_cancellable"
                )
            suppressed = await notification_intent_repo.suppress_pending_delivery_evidence(
                intent_id=str(intent["intent_id"]),
                conn=conn,
            )
            intent = await notification_intent_repo.update_intent_status(
                intent_id=str(intent["intent_id"]),
                classroom_id=resolved_classroom_id,
                intent_status="cancelled",
                audience_count=int(intent.get("audience_count") or 0),
                notification_count=int(intent.get("notification_count") or 0),
                delivery_count=int(intent.get("delivery_count") or 0),
                preference_evaluation_status=str(
                    intent.get("preference_evaluation_status") or "evaluated"
                ),
                rate_limit_status=str(intent.get("rate_limit_status") or "not_limited"),
                reason_code=payload.reason_code or "teacher_cancelled",
                audit_metadata={"suppressed_pending_delivery_count": suppressed},
                conn=conn,
            )
            await notification_intent_repo.append_intent_event(
                intent_id=str(intent["intent_id"]),
                classroom_id=resolved_classroom_id,
                event_type="candidate_cancelled",
                previous_status=previous_status,
                next_status="cancelled",
                actor_subject_id=teacher_id,
                reason_code=payload.reason_code or "teacher_cancelled",
                request_id=normalized_request_id,
                audit_metadata={
                    "delivery_authority_preserved": True,
                    "suppressed_pending_delivery_count": suppressed,
                },
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    rows = await notification_intent_repo.list_intents_for_classroom(
        classroom_id=resolved_classroom_id,
    )
    projection = _projection_from_rows(rows)
    item = _intent_item_from_row(intent)
    _emit_notification_intent_event(
        event_type="candidate_cancelled",
        result="cancelled",
        classroom_id=resolved_classroom_id,
        teacher_id=teacher_id,
        intent_id=str(item.intent_id),
        intent_type=item.intent_type,
        status=item.status,
        reason_code=item.reason_code,
    )
    return schemas.StudioClassroomNotificationIntentResponse(
        notifications=projection,
        intent=item,
    )
