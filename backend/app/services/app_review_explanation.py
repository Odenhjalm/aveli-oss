from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict

from . import decision_intelligence
from .app_review_audit_store import (
    IndexedObservabilityEventStore,
    get_default_audit_event_store,
)
from .app_review_cache import ExplanationCache, get_default_explanation_cache
from .decision_intelligence import APPLE_VERIFY_STAGE_ORDER

FinalVerificationStatus = Literal["SUCCESS", "FAILED"]
ReplayProvider = Callable[[str], Mapping[str, Any]]

_STAGE_INDEX = {stage: index for index, stage in enumerate(APPLE_VERIFY_STAGE_ORDER)}
_SAFE_REASON_RE = re.compile(r"[^a-z0-9_]+")


class AppReviewIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    flow_id: str
    created_at: str | None
    environment: str | None


class AppReviewEntryStateSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    onboarding_completed: bool | None
    membership_active: bool | None
    needs_payment: bool | None
    resolved_initial_route: str | None


class AppReviewRouteDecisionTrace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    flow_id: str | None = None
    input_state: dict[str, Any]
    evaluated_conditions: list[dict[str, Any]]
    decision_path: list[str]
    final_route: str | None
    decision_reason_class: str | None
    timestamp: str | None


class AppReviewStoreKitLifecycleSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: str | None
    purchase_started: bool
    purchase_completed: bool
    verify_requested: bool


class AppReviewAppleStageEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp: str | None
    stage: str | None
    event_type: str | None
    source: str | None
    status_class: str | None
    success: bool | None
    failure_cluster: str | None = None
    failure_reason_class: str | None = None


class AppReviewAppleVerificationBreakdown(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage_timeline: list[AppReviewAppleStageEvent]
    final_verification_status: FinalVerificationStatus
    failure_cluster: str | None
    failure_reason_class: str | None


class AppReviewSettlementOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid")

    settled: bool
    membership_activated: bool
    settlement_event_id: str | None


class AppReviewExplanation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "app_review_explanation_v1"
    authority_note: str = "observability_not_authority"
    identity: AppReviewIdentity
    entry_state_summary: AppReviewEntryStateSummary
    router_decision_chain: list[AppReviewRouteDecisionTrace]
    final_route: str | None
    decision_reason_class: str | None
    storekit_lifecycle_summary: AppReviewStoreKitLifecycleSummary
    apple_verification_breakdown: AppReviewAppleVerificationBreakdown
    settlement_outcome: AppReviewSettlementOutcome


class AppReviewExplanationEngine:
    def __init__(
        self,
        replay_provider: ReplayProvider | None = None,
        *,
        cache: ExplanationCache | None = None,
        audit_event_store: IndexedObservabilityEventStore | None = None,
        use_cache: bool = True,
    ) -> None:
        self._replay_provider = replay_provider or decision_intelligence.replay_flow
        self._cache = cache or get_default_explanation_cache()
        self._audit_event_store = audit_event_store or get_default_audit_event_store()
        self._use_cache = use_cache

    def build_explanation(self, flow_id: str) -> AppReviewExplanation:
        revision = self._audit_event_store.revision_for_flow(flow_id)
        if self._use_cache:
            cached = self._cache.get_explanation(flow_id, revision=revision)
            if cached is not None:
                return cached
        replay = self._replay_provider(flow_id)
        explanation = self.build_from_replay(replay)
        if self._use_cache:
            self._cache.set_explanation(
                flow_id,
                revision=revision,
                explanation=explanation,
            )
        return explanation

    def build_from_replay(self, replay: Mapping[str, Any]) -> AppReviewExplanation:
        ordered_events = _ordered_events(replay.get("ordered_events") or [])
        flow_id = _text(replay.get("flow_id")) or _first_text(
            event.get("flow_id") for event in ordered_events
        )
        route_events = _timeline_events(replay, "routing_decision")
        if not route_events:
            route_events = [
                event
                for event in ordered_events
                if _text(event.get("event_type")) == "route_decision_trace"
            ]
        route_events = _ordered_events(route_events)
        storekit_events = _ordered_events(
            _timeline_events(replay, "storekit_lifecycle")
        )
        apple_stage_events = _ordered_events(
            [
                *_timeline_events(replay, "apple_verify_stages"),
                *_timeline_events(replay, "settlement_handoff"),
            ]
        )

        route_chain = [_route_decision_trace(event) for event in route_events]
        entry_summary = _entry_state_summary(route_chain)
        storekit_summary = _storekit_lifecycle_summary(storekit_events)
        apple_breakdown = _apple_verification_breakdown(
            apple_stage_events,
            storekit_events,
        )
        settlement_outcome = _settlement_outcome(ordered_events)

        return AppReviewExplanation(
            identity=AppReviewIdentity(
                flow_id=flow_id or "",
                created_at=_first_text(
                    event.get("timestamp") for event in ordered_events
                ),
                environment=_first_environment(ordered_events),
            ),
            entry_state_summary=entry_summary,
            router_decision_chain=route_chain,
            final_route=route_chain[-1].final_route if route_chain else None,
            decision_reason_class=(
                _canonical_reason(route_chain[-1].decision_reason_class)
                if route_chain
                else None
            ),
            storekit_lifecycle_summary=storekit_summary,
            apple_verification_breakdown=apple_breakdown,
            settlement_outcome=settlement_outcome,
        )


def build_explanation(flow_id: str) -> AppReviewExplanation:
    return AppReviewExplanationEngine().build_explanation(flow_id)


def build_explanation_dict(flow_id: str) -> dict[str, Any]:
    return build_explanation(flow_id).model_dump(mode="json")


def _ordered_events(events: Any) -> list[dict[str, Any]]:
    if not isinstance(events, list):
        return []
    normalized = [dict(event) for event in events if isinstance(event, Mapping)]
    return sorted(
        normalized,
        key=lambda event: (
            _text(event.get("timestamp")) or "",
            _STAGE_INDEX.get(_text(event.get("stage")) or "", len(_STAGE_INDEX)),
            _text(event.get("event_type")) or "",
        ),
    )


def _timeline_events(replay: Mapping[str, Any], bucket: str) -> list[dict[str, Any]]:
    timeline = replay.get("reconstructed_timeline")
    if not isinstance(timeline, Mapping):
        return []
    events = timeline.get(bucket)
    return _ordered_events(events if isinstance(events, list) else [])


def _route_decision_trace(event: Mapping[str, Any]) -> AppReviewRouteDecisionTrace:
    fields = _fields(event)
    return AppReviewRouteDecisionTrace(
        flow_id=_text(event.get("flow_id")) or _text(fields.get("flow_id")),
        input_state=_safe_dict(fields.get("input_state")),
        evaluated_conditions=_safe_dict_list(fields.get("evaluated_conditions")),
        decision_path=_safe_string_list(fields.get("decision_path")),
        final_route=_text(fields.get("final_route")),
        decision_reason_class=_canonical_reason(fields.get("decision_reason_class")),
        timestamp=_text(fields.get("timestamp")) or _text(event.get("timestamp")),
    )


def _entry_state_summary(
    route_chain: list[AppReviewRouteDecisionTrace],
) -> AppReviewEntryStateSummary:
    input_state: Mapping[str, Any] = route_chain[0].input_state if route_chain else {}
    return AppReviewEntryStateSummary(
        onboarding_completed=_optional_bool(input_state.get("onboarding_completed")),
        membership_active=_optional_bool(input_state.get("membership_active")),
        needs_payment=_optional_bool(input_state.get("needs_payment")),
        resolved_initial_route=route_chain[0].final_route if route_chain else None,
    )


def _storekit_lifecycle_summary(
    events: list[Mapping[str, Any]],
) -> AppReviewStoreKitLifecycleSummary:
    event_types = {_text(event.get("event_type")) for event in events}
    product_id = _first_text(_fields(event).get("product_id") for event in events)
    return AppReviewStoreKitLifecycleSummary(
        product_id=product_id,
        purchase_started="purchase_started" in event_types,
        purchase_completed="purchase_completed" in event_types,
        verify_requested="verify_request_started" in event_types,
    )


def _apple_verification_breakdown(
    apple_events: list[Mapping[str, Any]],
    storekit_events: list[Mapping[str, Any]],
) -> AppReviewAppleVerificationBreakdown:
    stage_timeline = [_apple_stage_event(event) for event in apple_events]
    failed_events = [
        event
        for event in [*apple_events, *storekit_events]
        if _text(event.get("stage")) in {"FAILED", "VERIFY_FAILURE"}
        or _text(event.get("event_type")) == "verify_failed"
    ]
    success_seen = any(
        (
            _text(event.get("stage")) == "VALIDATION_RESULT"
            and _optional_bool(_fields(event).get("success")) is True
        )
        or _text(event.get("event_type")) == "verify_success"
        for event in [*apple_events, *storekit_events]
    )
    final_status: FinalVerificationStatus = (
        "FAILED" if failed_events or not success_seen else "SUCCESS"
    )
    failure = failed_events[0] if failed_events else {}
    failure_fields = _fields(failure)
    return AppReviewAppleVerificationBreakdown(
        stage_timeline=stage_timeline,
        final_verification_status=final_status,
        failure_cluster=_text(failure.get("cluster_type"))
        or _text(failure_fields.get("cluster_type")),
        failure_reason_class=_canonical_reason(
            failure_fields.get("failure_reason_class")
        ),
    )


def _apple_stage_event(event: Mapping[str, Any]) -> AppReviewAppleStageEvent:
    fields = _fields(event)
    return AppReviewAppleStageEvent(
        timestamp=_text(event.get("timestamp")) or _text(fields.get("timestamp")),
        stage=_text(event.get("stage")) or _text(fields.get("stage")),
        event_type=_text(event.get("event_type")) or _text(fields.get("event_type")),
        source=_text(event.get("source")) or _text(fields.get("source")),
        status_class=_text(fields.get("status_class")),
        success=_optional_bool(fields.get("success")),
        failure_cluster=_text(event.get("cluster_type"))
        or _text(fields.get("cluster_type")),
        failure_reason_class=_canonical_reason(fields.get("failure_reason_class")),
    )


def _settlement_outcome(events: list[Mapping[str, Any]]) -> AppReviewSettlementOutcome:
    fields = [_fields(event) for event in events]
    settlement_event_id = _first_text(
        field.get("settlement_event_id") for field in fields
    )
    settled = bool(
        settlement_event_id
        or any(
            _text(field.get("response_status")) == "settled"
            or _text(field.get("status")) == "settled"
            for field in fields
        )
    )
    membership_activated = any(
        _optional_bool(field.get("membership_active")) is True for field in fields
    )
    return AppReviewSettlementOutcome(
        settled=settled,
        membership_activated=membership_activated,
        settlement_event_id=settlement_event_id,
    )


def _first_environment(events: list[Mapping[str, Any]]) -> str | None:
    return _first_text(
        event.get("environment") or _fields(event).get("environment")
        for event in events
    )


def _fields(event: Mapping[str, Any]) -> dict[str, Any]:
    fields = event.get("fields")
    if isinstance(fields, Mapping):
        return dict(fields)
    return {}


def _safe_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _safe_dict_list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [dict(item) for item in value if isinstance(item, Mapping)]


def _safe_string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in (_text(item) for item in value) if item is not None]


def _first_text(values: Any) -> str | None:
    for value in values:
        text = _text(value)
        if text:
            return text
    return None


def _text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _canonical_reason(value: Any) -> str | None:
    normalized = str(value or "").strip().lower()
    if not normalized:
        return None
    return _SAFE_REASON_RE.sub("_", normalized).strip("_") or None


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
    "AppReviewExplanation",
    "AppReviewExplanationEngine",
    "build_explanation",
    "build_explanation_dict",
]
