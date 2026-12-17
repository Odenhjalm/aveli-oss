
from __future__ import annotations

import logging

from .. import schemas


logger = logging.getLogger(__name__)

FUNNEL_SINK_POLICY = "D-JOIN-FUNNEL-SINK-2026-07-31-v1"


def record_join_funnel_event(
    *,
    classroom_id: str,
    subject_id: str,
    event: schemas.ClassroomLiveJoinFunnelEvent,
) -> None:
    logger.info(
        "classroom_live_join_funnel_%s",
        event.funnel_event,
        extra={
            "classroom_live_join_funnel": {
                "event_type": event.funnel_event,
                "result": _result_for(event.funnel_event),
                "policy": FUNNEL_SINK_POLICY,
                # Authenticated identity — never taken from the client body.
                "classroom_id": classroom_id,
                "subject_id": subject_id,
                "audience": event.audience,
                "attempt_id": event.attempt_id,
                "gathering_id": (
                    str(event.gathering_id) if event.gathering_id else None
                ),
                "live_state": event.live_state,
                "can_join_live": event.can_join_live,
                "transport_phase": event.transport_phase,
                "failure_reason_code": event.failure_reason_code,
                "failure_kind": event.failure_kind,
                "failure_class": event.failure_class,
                "http_status_class": event.http_status_class,
                "duration_ms": event.duration_ms,
                # Posture flags, matching the sibling live-classroom emitters.
                "client_reported": True,
                "raw_token_logged": False,
                "provider_secret_logged": False,
                "provider_authority": False,
                "frontend_authority": False,
                "lifecycle_mutation": False,
                "attendance_mutation": False,
                "presence_mutation": False,
                "durable_evidence_written": False,
            }
        },
    )


def _result_for(funnel_event: schemas.ClassroomLiveJoinFunnelEventType) -> str:
    if funnel_event == "join_requested":
        return "started"
    if funnel_event in ("token_issued", "transport_connected"):
        return "progressed"
    return "failure"
