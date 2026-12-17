from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Iterable, Literal, Mapping

from ..observability import log_buffer
from .app_review_audit_store import get_default_audit_event_store

AppleFailureClusterType = Literal[
    "JWS_MISSING",
    "APPLE_REJECTED",
    "NETWORK_FAILURE",
    "VALIDATION_MISMATCH",
    "UNKNOWN_EDGE_CASE",
]

APPLE_VERIFY_STAGE_ORDER: tuple[str, ...] = (
    "VERIFY_REQUEST_RECEIVED",
    "VERIFY_REQUEST_VALIDATED",
    "APPLE_VERIFY_START",
    "APPLE_RESPONSE_RECEIVED",
    "VALIDATION_RESULT",
    "SETTLEMENT_HANDOFF",
    "VERIFY_FAILURE",
    "RECEIVED",
    "JWS_PRESENT_CHECK",
    "JWS_PARSE",
    "STOREKIT2_VERIFY_CALL",
    "APPLE_RESPONSE_RECEIVED",
    "VALIDATION_RESULT",
    "SETTLEMENT_HANDOFF",
    "FAILED",
)

_STAGE_INDEX = {stage: index for index, stage in enumerate(APPLE_VERIFY_STAGE_ORDER)}
_APPLE_VERIFY_FAILURE_STAGES = {"FAILED", "VERIFY_FAILURE"}
_APPLE_REJECTED_REASONS = {
    "apple_response_failed",
    "jws_parse_failed",
    "verification_failed",
}
_NETWORK_FAILURE_REASONS = {
    "configuration_missing",
    "network_failure",
    "provider_disabled",
}
_VALIDATION_MISMATCH_REASONS = {
    "account_binding_mismatch",
    "mapping_missing",
    "settlement_failed",
    "transaction_mismatch",
    "validation_rejected",
}


def classify_apple_failure_cluster(
    *,
    stage: str | None,
    reason_class: str | None,
    http_status_code: int | None,
    environment: str | None,
    has_jws: bool | None,
    has_transaction_id: bool | None,
) -> AppleFailureClusterType:
    del environment
    normalized_reason = _normalize(reason_class)
    status_code = int(http_status_code or 0)

    if normalized_reason == "jws_missing":
        return "JWS_MISSING"
    if normalized_reason in _NETWORK_FAILURE_REASONS or status_code in {503, 504}:
        return "NETWORK_FAILURE"
    if (
        normalized_reason in _VALIDATION_MISMATCH_REASONS
        or status_code == 409
        or has_transaction_id is False
    ):
        return "VALIDATION_MISMATCH"
    if normalized_reason in _APPLE_REJECTED_REASONS or (
        status_code == 422 and has_jws is True
    ):
        return "APPLE_REJECTED"
    if has_jws is False:
        return "JWS_MISSING"
    if _normalize(stage) in {"failed", "verify_failure"}:
        return "UNKNOWN_EDGE_CASE"
    return "UNKNOWN_EDGE_CASE"


def replay_flow(flow_id: str, *, limit: int | None = None) -> dict[str, Any]:
    normalized_flow_id = _normalize_flow_id(flow_id)
    indexed_events = get_default_audit_event_store().list_by_flow_id(normalized_flow_id)
    if indexed_events:
        if limit is not None:
            indexed_events = indexed_events[-limit:]
        return replay_flow_from_events(normalized_flow_id, indexed_events)
    events = log_buffer.list_events(limit=limit or 500)
    return replay_flow_from_events(normalized_flow_id, events)


def replay_flow_from_events(
    flow_id: str,
    events: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    normalized_flow_id = _normalize_flow_id(flow_id)
    normalized_events = [
        event
        for event in (_normalize_event(raw) for raw in events)
        if event is not None and event.get("flow_id") == normalized_flow_id
    ]
    ordered_events = sorted(
        normalized_events,
        key=lambda event: (
            _timestamp_sort_key(event.get("timestamp")),
            _STAGE_INDEX.get(str(event.get("stage") or ""), len(_STAGE_INDEX)),
            str(event.get("event_type") or ""),
        ),
    )

    grouped_by_stage: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for event in ordered_events:
        stage = str(event.get("stage") or "UNSTAGED")
        grouped_by_stage[stage].append(event)

    return {
        "schema_version": "phase2_decision_intelligence_v1",
        "authority_note": "observability_not_authority",
        "flow_id": normalized_flow_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "event_count": len(ordered_events),
        "ordered_events": ordered_events,
        "grouped_by_stage": dict(grouped_by_stage),
        "reconstructed_timeline": {
            "entry_state": _timeline_bucket(ordered_events, "entry_state"),
            "routing_decision": _timeline_bucket(ordered_events, "routing_decision"),
            "storekit_lifecycle": _timeline_bucket(
                ordered_events,
                "storekit_lifecycle",
            ),
            "apple_verify_stages": _timeline_bucket(
                ordered_events,
                "apple_verify_stages",
            ),
            "settlement_handoff": _timeline_bucket(
                ordered_events,
                "settlement_handoff",
            ),
        },
    }


def _timeline_bucket(
    events: Iterable[dict[str, Any]],
    bucket: str,
) -> list[dict[str, Any]]:
    return [event for event in events if event.get("timeline_bucket") == bucket]


def _normalize_event(raw: Mapping[str, Any]) -> dict[str, Any] | None:
    fields = _event_fields(raw)
    flow_id = _normalize_flow_id(fields.get("flow_id"))
    if not flow_id:
        return None
    stage = _optional_text(fields.get("stage"))
    event_type = _optional_text(fields.get("event_type")) or _optional_text(
        raw.get("event")
    )
    timestamp = (
        _optional_text(fields.get("timestamp"))
        or _optional_text(raw.get("timestamp"))
        or _optional_text(raw.get("wall_time_utc"))
    )
    cluster_type = fields.get("cluster_type")
    if (
        cluster_type is None
        and stage in _APPLE_VERIFY_FAILURE_STAGES
        and _looks_like_apple_failure(fields, event_type)
    ):
        cluster_type = classify_apple_failure_cluster(
            stage=stage,
            reason_class=_optional_text(fields.get("failure_reason_class")),
            http_status_code=_optional_int(fields.get("http_status_code")),
            environment=_optional_text(fields.get("environment")),
            has_jws=_optional_bool(fields.get("has_jws")),
            has_transaction_id=_optional_bool(fields.get("has_transaction_id")),
        )
    return {
        "timestamp": timestamp,
        "flow_id": flow_id,
        "source": _optional_text(fields.get("source")) or _source_for_raw(raw),
        "stage": stage,
        "event_type": event_type,
        "timeline_bucket": _timeline_bucket_for_event(raw, fields, event_type, stage),
        "cluster_type": cluster_type,
        "severity": raw.get("severity") or raw.get("level"),
        "message": raw.get("message"),
        "fields": _safe_replay_fields(fields),
        "environment": _optional_text(fields.get("environment"))
        or _optional_text(raw.get("environment")),
    }


def _event_fields(raw: Mapping[str, Any]) -> dict[str, Any]:
    fields = raw.get("fields")
    if isinstance(fields, Mapping):
        return dict(fields)
    data = raw.get("data")
    if isinstance(data, Mapping):
        return dict(data)
    return {
        key: value
        for key, value in raw.items()
        if key
        in {
            "bundle_id",
            "cluster_type",
            "detail",
            "environment",
            "error_code",
            "error_cluster",
            "event_type",
            "exception_type",
            "failure_reason_class",
            "has_bundle_id",
            "flow_id",
            "has_jws",
            "has_transaction_id",
            "http_status_code",
            "product_id",
            "product_type",
            "request_id",
            "source",
            "stage",
            "status_code",
            "status_class",
            "success",
            "timestamp",
            "transaction_id",
            "verification_stage",
        }
    }


def _safe_replay_fields(fields: Mapping[str, Any]) -> dict[str, Any]:
    allowed = {
        "cluster_type",
        "bundle_id",
        "decision_path",
        "decision_reason_class",
        "detail",
        "environment",
        "error_code",
        "error_cluster",
        "evaluated_conditions",
        "event_type",
        "exception_type",
        "failure_reason_class",
        "final_route",
        "has_bundle_id",
        "has_jws",
        "has_transaction_id",
        "http_status_code",
        "input_state",
        "membership_active",
        "membership_id",
        "order_id",
        "payment_id",
        "product_id",
        "product_type",
        "response_status",
        "request_id",
        "settlement_event_id",
        "settleable",
        "source",
        "stage",
        "status",
        "status_code",
        "status_class",
        "success",
        "terminal_status",
        "timestamp",
        "transaction_id",
        "verification_stage",
        "verification_source",
    }
    return log_buffer.sanitize_value(
        {key: value for key, value in fields.items() if key in allowed}
    )


def _timeline_bucket_for_event(
    raw: Mapping[str, Any],
    fields: Mapping[str, Any],
    event_type: str | None,
    stage: str | None,
) -> str:
    event_name = _normalize(raw.get("event_name") or raw.get("event") or event_type)
    source = _normalize(fields.get("source"))
    if "route_decision" in event_name or event_type == "route_decision_trace":
        return "routing_decision"
    if "entry_state" in event_name:
        return "entry_state"
    if (
        source == "frontend"
        or event_name.startswith("purchase_")
        or event_name.startswith("verify_")
    ):
        return "storekit_lifecycle"
    if stage == "SETTLEMENT_HANDOFF":
        return "settlement_handoff"
    if stage in APPLE_VERIFY_STAGE_ORDER or event_name == "apple_iap_verify_stage":
        return "apple_verify_stages"
    return "unknown"


def _looks_like_apple_failure(
    fields: Mapping[str, Any], event_type: str | None
) -> bool:
    if _optional_text(fields.get("failure_reason_class")):
        return True
    return event_type in {"apple_iap_verify_stage", "verify_failed"}


def _source_for_raw(raw: Mapping[str, Any]) -> str:
    logger = _optional_text(raw.get("logger")) or ""
    if "apple_iap_verification" in logger:
        return "backend"
    if raw.get("category") == "PAYMENT":
        return "frontend"
    return "unknown"


def _timestamp_sort_key(value: Any) -> datetime:
    text = _optional_text(value)
    if not text:
        return datetime.min.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _normalize_flow_id(value: Any) -> str:
    normalized = str(value or "").strip()
    if len(normalized) > 128:
        return ""
    return normalized


def _normalize(value: Any) -> str:
    return str(value or "").strip().lower()


def _optional_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _optional_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _optional_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized == "true":
            return True
        if normalized == "false":
            return False
    return None


__all__ = [
    "APPLE_VERIFY_STAGE_ORDER",
    "AppleFailureClusterType",
    "classify_apple_failure_cluster",
    "replay_flow",
    "replay_flow_from_events",
]
