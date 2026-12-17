from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from threading import Lock
from typing import Any, Mapping, NoReturn

from pydantic import BaseModel, ConfigDict

from ..observability import log_buffer
from .app_review_cache import get_default_explanation_cache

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


class ImmutableAuditViolation(RuntimeError):
    pass


class ImmutableAuditContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    append_only: bool = True
    explanations_are_derived: bool = True
    policy_evaluations_are_versioned_snapshots: bool = True
    mutation_attempts_fail_hard: bool = True


class IndexedObservabilityEventStore:
    def __init__(self) -> None:
        self._lock = Lock()
        self._events_by_id: dict[str, dict[str, Any]] = {}
        self._flow_index: dict[str, set[str]] = defaultdict(set)
        self._stage_index: dict[str, set[str]] = defaultdict(set)
        self._cluster_index: dict[str, set[str]] = defaultdict(set)
        self._route_decision_index: set[str] = set()
        self._policy_version_index: dict[str, set[str]] = defaultdict(set)
        self._revision = 0

    @property
    def revision(self) -> int:
        with self._lock:
            return self._revision

    def revision_for_flow(self, flow_id: str | None) -> int:
        normalized_flow_id = _normalized_text(flow_id)
        with self._lock:
            return self._revision + len(self._flow_index.get(normalized_flow_id, set()))

    def append_event(self, event: Mapping[str, Any]) -> dict[str, Any]:
        sanitized = _sanitize_event(event)
        fields = _event_fields(sanitized)
        flow_id = _normalized_text(fields.get("flow_id"))
        policy_version_id = _normalized_text(
            fields.get("policy_version_id") or sanitized.get("policy_version_id")
        )
        stage = _normalized_text(fields.get("stage") or sanitized.get("stage"))
        cluster_type = _normalized_text(
            fields.get("cluster_type") or sanitized.get("cluster_type")
        )
        event_type = _normalized_text(
            fields.get("event_type")
            or sanitized.get("event_type")
            or sanitized.get("event")
        )

        with self._lock:
            self._revision += 1
            event_id = f"app-review-audit-{self._revision:012d}"
            stored = {
                **sanitized,
                "audit_event_id": event_id,
                "audit_observed_at": _now_iso(),
            }
            self._events_by_id[event_id] = stored
            if flow_id:
                self._flow_index[flow_id].add(event_id)
            if stage:
                self._stage_index[stage].add(event_id)
            if cluster_type:
                self._cluster_index[cluster_type].add(event_id)
            if policy_version_id:
                self._policy_version_index[policy_version_id].add(event_id)
            if _is_route_decision_event(sanitized, event_type):
                self._route_decision_index.add(event_id)

        cache = get_default_explanation_cache()
        if flow_id:
            cache.invalidate_flow(flow_id)
        if policy_version_id:
            cache.invalidate_policy(policy_version_id)
        return _copy_event(stored)

    def list_by_flow_id(self, flow_id: str) -> list[dict[str, Any]]:
        return self._list_by_index(self._flow_index, _normalized_text(flow_id))

    def list_by_stage(self, stage: str) -> list[dict[str, Any]]:
        return self._list_by_index(self._stage_index, _normalized_text(stage))

    def list_by_cluster_type(self, cluster_type: str) -> list[dict[str, Any]]:
        return self._list_by_index(
            self._cluster_index,
            _normalized_text(cluster_type),
        )

    def list_route_decisions(self) -> list[dict[str, Any]]:
        with self._lock:
            return _ordered_events(
                self._events_by_id[event_id]
                for event_id in sorted(self._route_decision_index)
            )

    def list_by_policy_version(self, policy_version_id: str) -> list[dict[str, Any]]:
        return self._list_by_index(
            self._policy_version_index,
            _normalized_text(policy_version_id),
        )

    def update_event(self, audit_event_id: str, patch: Mapping[str, Any]) -> NoReturn:
        del audit_event_id, patch
        raise ImmutableAuditViolation("Observability audit events are append-only")

    def delete_event(self, audit_event_id: str) -> NoReturn:
        del audit_event_id
        raise ImmutableAuditViolation("Observability audit events are append-only")

    def clear_events(self) -> NoReturn:
        raise ImmutableAuditViolation("Observability audit events are append-only")

    def _list_by_index(
        self,
        index: Mapping[str, set[str]],
        key: str,
    ) -> list[dict[str, Any]]:
        with self._lock:
            event_ids = set(index.get(key, set()))
            events = [self._events_by_id[event_id] for event_id in event_ids]
        return _ordered_events(events)


_DEFAULT_AUDIT_STORE = IndexedObservabilityEventStore()


def get_default_audit_event_store() -> IndexedObservabilityEventStore:
    return _DEFAULT_AUDIT_STORE


def immutable_audit_contract() -> ImmutableAuditContract:
    return ImmutableAuditContract()


def _sanitize_event(event: Mapping[str, Any]) -> dict[str, Any]:
    sanitized = log_buffer.sanitize_value(dict(event))
    return sanitized if isinstance(sanitized, dict) else {}


def _event_fields(event: Mapping[str, Any]) -> dict[str, Any]:
    fields = event.get("fields")
    if isinstance(fields, Mapping):
        return dict(fields)
    data = event.get("data")
    if isinstance(data, Mapping):
        return dict(data)
    return dict(event)


def _is_route_decision_event(event: Mapping[str, Any], event_type: str) -> bool:
    event_name = _normalized_text(event.get("event_name") or event.get("event"))
    return event_type == "route_decision_trace" or "route_decision" in event_name


def _ordered_events(events: Any) -> list[dict[str, Any]]:
    return [
        _copy_event(event)
        for event in sorted(
            [dict(event) for event in events],
            key=lambda item: (
                _text(item.get("timestamp"))
                or _text(_event_fields(item).get("timestamp"))
                or "",
                _STAGE_INDEX.get(
                    _text(item.get("stage"))
                    or _text(_event_fields(item).get("stage"))
                    or "",
                    len(_STAGE_INDEX),
                ),
                _text(item.get("event_type"))
                or _text(_event_fields(item).get("event_type"))
                or _text(item.get("event"))
                or "",
                _text(item.get("audit_event_id")) or "",
            ),
        )
    ]


def _copy_event(event: Mapping[str, Any]) -> dict[str, Any]:
    return log_buffer.sanitize_value(dict(event))


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _normalized_text(value: Any) -> str:
    return str(value or "").strip()


def _text(value: Any) -> str | None:
    normalized = _normalized_text(value)
    return normalized or None


__all__ = [
    "ImmutableAuditContract",
    "ImmutableAuditViolation",
    "IndexedObservabilityEventStore",
    "get_default_audit_event_store",
    "immutable_audit_contract",
]
