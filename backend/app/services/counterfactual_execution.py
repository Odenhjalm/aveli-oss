from __future__ import annotations

from hashlib import sha256
import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .app_review_audit_store import (
    IndexedObservabilityEventStore,
    get_default_audit_event_store,
)
from .app_review_cache import ExplanationCache, get_default_explanation_cache
from .app_review_explanation import AppReviewExplanation, AppReviewExplanationEngine
from .decision_intelligence import (
    AppleFailureClusterType,
    classify_apple_failure_cluster,
    replay_flow_from_events,
)

_BASE_TIMESTAMP = "2026-01-01T00:00:00+00:00"
_PRODUCT_ID = "org.example.membership.counterfactual"


class EntryStateOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    onboarding_completed: bool | None = None
    membership_active: bool | None = None
    needs_payment: bool | None = None


class RouterOverrideFlags(BaseModel):
    model_config = ConfigDict(extra="forbid")

    force_route: str | None = None
    simulate_condition_flips: dict[str, bool] = Field(default_factory=dict)


class StoreKitEventInjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purchase_started: bool = False
    purchase_completed: bool = False
    verify_called: bool = False


class AppleFailureInjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    force_stage_failure: str | None = None
    forced_cluster_type: AppleFailureClusterType | None = None
    forced_reason_class: str | None = None


class CounterfactualScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str | None = None
    baseline_flow_id: str | None = None
    entry_state: EntryStateOverride = Field(default_factory=EntryStateOverride)
    router: RouterOverrideFlags = Field(default_factory=RouterOverrideFlags)
    storekit: StoreKitEventInjection = Field(default_factory=StoreKitEventInjection)
    apple_failure: AppleFailureInjection = Field(default_factory=AppleFailureInjection)


class CounterfactualComparisonDiff(BaseModel):
    model_config = ConfigDict(extra="forbid")

    route_changes: dict[str, Any]
    storekit_changes: dict[str, Any]
    apple_verification_changes: dict[str, Any]
    settlement_differences: dict[str, Any]
    failure_cluster_changes: dict[str, Any]


class CounterfactualResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    baseline_flow_id: str | None
    synthetic_flow_id: str
    baseline_explanation: AppReviewExplanation | None
    counterfactual_explanation: AppReviewExplanation
    comparison_diff: CounterfactualComparisonDiff
    deterministic_pass: bool


class CounterfactualExecutionEngine:
    def __init__(
        self,
        *,
        baseline_explanation_engine: AppReviewExplanationEngine | None = None,
        cache: ExplanationCache | None = None,
        audit_event_store: IndexedObservabilityEventStore | None = None,
        use_cache: bool = True,
    ) -> None:
        self._baseline_explanation_engine = (
            baseline_explanation_engine or AppReviewExplanationEngine()
        )
        self._cache = cache or get_default_explanation_cache()
        self._audit_event_store = audit_event_store or get_default_audit_event_store()
        self._use_cache = use_cache

    def run_counterfactual(
        self,
        scenario: CounterfactualScenario,
    ) -> CounterfactualResult:
        scenario_id = _scenario_id(scenario)
        scenario_hash = _hash_payload(scenario)
        synthetic_flow_id = _synthetic_flow_id(
            scenario,
            scenario_id=scenario_id,
        )
        baseline_flow_id = _normalized_text(scenario.baseline_flow_id)
        cache_revision = (
            self._audit_event_store.revision_for_flow(baseline_flow_id)
            if baseline_flow_id
            else 0
        )
        if self._use_cache:
            cached = self._cache.get_counterfactual_result(
                scenario_hash,
                revision=cache_revision,
            )
            if cached is not None:
                return cached
        baseline_explanation = (
            self._baseline_explanation_engine.build_explanation(baseline_flow_id)
            if baseline_flow_id
            else None
        )

        synthetic_replay = replay_flow_from_events(
            synthetic_flow_id,
            _synthetic_events(scenario, scenario_id, synthetic_flow_id),
        )
        replay_provider = _synthetic_replay_provider(
            synthetic_flow_id,
            synthetic_replay,
        )
        counterfactual_engine = AppReviewExplanationEngine(
            replay_provider=replay_provider
        )
        counterfactual_explanation = counterfactual_engine.build_explanation(
            synthetic_flow_id
        )
        repeated_explanation = counterfactual_engine.build_explanation(
            synthetic_flow_id
        )

        result = CounterfactualResult(
            scenario_id=scenario_id,
            baseline_flow_id=baseline_flow_id,
            synthetic_flow_id=synthetic_flow_id,
            baseline_explanation=baseline_explanation,
            counterfactual_explanation=counterfactual_explanation,
            comparison_diff=_comparison_diff(
                baseline_explanation,
                counterfactual_explanation,
            ),
            deterministic_pass=(
                counterfactual_explanation.model_dump(mode="json")
                == repeated_explanation.model_dump(mode="json")
            ),
        )
        if self._use_cache:
            self._cache.set_counterfactual_result(
                scenario_hash,
                revision=cache_revision,
                result=result,
            )
        return result


def _synthetic_replay_provider(
    synthetic_flow_id: str,
    synthetic_replay: dict[str, Any],
):
    def _provider(flow_id: str) -> dict[str, Any]:
        if flow_id != synthetic_flow_id:
            return replay_flow_from_events(flow_id, [])
        return synthetic_replay

    return _provider


def _synthetic_events(
    scenario: CounterfactualScenario,
    scenario_id: str,
    synthetic_flow_id: str,
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = [
        _route_event(scenario, scenario_id, synthetic_flow_id)
    ]
    if scenario.storekit.purchase_started:
        events.append(
            _storekit_event(
                synthetic_flow_id,
                timestamp="2026-01-01T00:00:02+00:00",
                stage="RECEIVED",
                event_type="purchase_started",
            )
        )
    if scenario.storekit.purchase_completed:
        events.append(
            _storekit_event(
                synthetic_flow_id,
                timestamp="2026-01-01T00:00:03+00:00",
                stage="JWS_PRESENT_CHECK",
                event_type="purchase_completed",
            )
        )
    if scenario.storekit.verify_called:
        events.append(
            _storekit_event(
                synthetic_flow_id,
                timestamp="2026-01-01T00:00:04+00:00",
                stage="STOREKIT2_VERIFY_CALL",
                event_type="verify_request_started",
            )
        )
    if _has_apple_failure(scenario.apple_failure):
        events.append(
            _apple_failure_event(
                scenario,
                synthetic_flow_id,
            )
        )
    elif scenario.storekit.verify_called:
        events.append(
            _apple_success_event(
                synthetic_flow_id,
            )
        )
    return events


def _route_event(
    scenario: CounterfactualScenario,
    scenario_id: str,
    synthetic_flow_id: str,
) -> dict[str, Any]:
    input_state = {
        "onboarding_completed": scenario.entry_state.onboarding_completed,
        "membership_active": scenario.entry_state.membership_active,
        "needs_payment": scenario.entry_state.needs_payment,
    }
    for key, value in sorted(scenario.router.simulate_condition_flips.items()):
        input_state[str(key)] = bool(value)

    evaluated_conditions = [
        {"condition": key, "result": value}
        for key, value in sorted(input_state.items())
    ]
    final_route = _normalized_text(scenario.router.force_route) or (
        "/counterfactual/unspecified"
    )
    decision_reason_class = (
        "counterfactual_forced_route"
        if _normalized_text(scenario.router.force_route)
        else "counterfactual_route_unspecified"
    )
    decision_path = [
        f"scenario_id={scenario_id}",
        *[
            f"{item['condition']}={_bool_or_unknown(item['result'])}"
            for item in evaluated_conditions
        ],
        f"final_route={final_route}",
    ]
    return {
        "event_name": "routing.route_decision_trace",
        "category": "ROUTING",
        "data": {
            "flow_id": synthetic_flow_id,
            "source": "frontend",
            "event_type": "route_decision_trace",
            "timestamp": _BASE_TIMESTAMP,
            "input_state": input_state,
            "evaluated_conditions": evaluated_conditions,
            "decision_path": decision_path,
            "final_route": final_route,
            "decision_reason_class": decision_reason_class,
        },
    }


def _storekit_event(
    synthetic_flow_id: str,
    *,
    timestamp: str,
    stage: str,
    event_type: str,
) -> dict[str, Any]:
    return {
        "event_name": f"payment.storekit.{event_type}",
        "category": "PAYMENT",
        "data": {
            "flow_id": synthetic_flow_id,
            "source": "frontend",
            "stage": stage,
            "event_type": event_type,
            "timestamp": timestamp,
            "product_id": _PRODUCT_ID,
            "has_jws": True,
            "has_transaction_id": True,
        },
    }


def _apple_failure_event(
    scenario: CounterfactualScenario,
    synthetic_flow_id: str,
) -> dict[str, Any]:
    failed_stage = (
        _normalized_text(scenario.apple_failure.force_stage_failure) or "FAILED"
    )
    reason_class = (
        _normalized_text(scenario.apple_failure.forced_reason_class)
        or "counterfactual_forced_failure"
    )
    cluster_type = scenario.apple_failure.forced_cluster_type or (
        classify_apple_failure_cluster(
            stage=failed_stage,
            reason_class=reason_class,
            http_status_code=422,
            environment="sandbox",
            has_jws=True,
            has_transaction_id=True,
        )
    )
    return {
        "timestamp": "2026-01-01T00:00:05+00:00",
        "level": "INFO",
        "logger": "app.apple_iap_verification",
        "event": "apple_iap_verify_stage",
        "message": "APPLE_IAP_VERIFY_STAGE",
        "fields": {
            "flow_id": synthetic_flow_id,
            "source": "backend",
            "stage": failed_stage,
            "event_type": "verify_failed",
            "timestamp": "2026-01-01T00:00:05+00:00",
            "environment": "sandbox",
            "failure_reason_class": reason_class,
            "cluster_type": cluster_type,
            "http_status_code": 422,
            "has_jws": True,
            "has_transaction_id": True,
            "status_class": "failure",
            "success": False,
        },
    }


def _apple_success_event(synthetic_flow_id: str) -> dict[str, Any]:
    return {
        "timestamp": "2026-01-01T00:00:05+00:00",
        "level": "INFO",
        "logger": "app.apple_iap_verification",
        "event": "apple_iap_verify_stage",
        "message": "APPLE_IAP_VERIFY_STAGE",
        "fields": {
            "flow_id": synthetic_flow_id,
            "source": "backend",
            "stage": "VALIDATION_RESULT",
            "event_type": "apple_iap_verify_stage",
            "timestamp": "2026-01-01T00:00:05+00:00",
            "environment": "sandbox",
            "product_id": _PRODUCT_ID,
            "status_class": "success",
            "success": True,
        },
    }


def _comparison_diff(
    baseline: AppReviewExplanation | None,
    counterfactual: AppReviewExplanation,
) -> CounterfactualComparisonDiff:
    return CounterfactualComparisonDiff(
        route_changes=_field_changes(
            baseline,
            counterfactual,
            {
                "final_route": lambda item: item.final_route,
                "decision_reason_class": lambda item: item.decision_reason_class,
                "entry_state_summary": lambda item: item.entry_state_summary.model_dump(
                    mode="json"
                ),
            },
        ),
        storekit_changes=_field_changes(
            baseline,
            counterfactual,
            {
                "storekit_lifecycle_summary": lambda item: item.storekit_lifecycle_summary.model_dump(
                    mode="json"
                ),
            },
        ),
        apple_verification_changes=_field_changes(
            baseline,
            counterfactual,
            {
                "final_verification_status": lambda item: item.apple_verification_breakdown.final_verification_status,
                "stage_timeline": lambda item: [
                    event.model_dump(mode="json")
                    for event in item.apple_verification_breakdown.stage_timeline
                ],
            },
        ),
        settlement_differences=_field_changes(
            baseline,
            counterfactual,
            {
                "settlement_outcome": lambda item: item.settlement_outcome.model_dump(
                    mode="json"
                ),
            },
        ),
        failure_cluster_changes=_field_changes(
            baseline,
            counterfactual,
            {
                "failure_cluster": lambda item: item.apple_verification_breakdown.failure_cluster,
                "failure_reason_class": lambda item: item.apple_verification_breakdown.failure_reason_class,
            },
        ),
    )


def _field_changes(
    baseline: AppReviewExplanation | None,
    counterfactual: AppReviewExplanation,
    extractors: dict[str, Any],
) -> dict[str, Any]:
    changes: dict[str, Any] = {}
    for key, extractor in extractors.items():
        baseline_value = extractor(baseline) if baseline is not None else None
        counterfactual_value = extractor(counterfactual)
        if baseline_value != counterfactual_value:
            changes[key] = {
                "baseline": baseline_value,
                "counterfactual": counterfactual_value,
            }
    return changes


def _scenario_id(scenario: CounterfactualScenario) -> str:
    explicit = _normalized_text(scenario.scenario_id)
    if explicit:
        return explicit
    return f"scenario-{_hash_payload(scenario, exclude_scenario_id=True)[:16]}"


def _synthetic_flow_id(
    scenario: CounterfactualScenario,
    *,
    scenario_id: str,
) -> str:
    payload = {
        "scenario_id": scenario_id,
        "baseline_flow_id": _normalized_text(scenario.baseline_flow_id),
        "scenario": scenario.model_dump(mode="json", exclude={"scenario_id"}),
    }
    digest = sha256(_canonical_json(payload).encode("utf-8")).hexdigest()[:20]
    return f"synthetic-flow-{digest}"


def _hash_payload(
    scenario: CounterfactualScenario,
    *,
    exclude_scenario_id: bool = False,
) -> str:
    exclude = {"scenario_id"} if exclude_scenario_id else None
    return sha256(
        _canonical_json(scenario.model_dump(mode="json", exclude=exclude)).encode(
            "utf-8"
        )
    ).hexdigest()


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)


def _has_apple_failure(injection: AppleFailureInjection) -> bool:
    return bool(
        _normalized_text(injection.force_stage_failure)
        or _normalized_text(injection.forced_reason_class)
        or injection.forced_cluster_type
    )


def _normalized_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _bool_or_unknown(value: Any) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    return "unknown"


__all__ = [
    "AppleFailureInjection",
    "CounterfactualComparisonDiff",
    "CounterfactualExecutionEngine",
    "CounterfactualResult",
    "CounterfactualScenario",
    "EntryStateOverride",
    "RouterOverrideFlags",
    "StoreKitEventInjection",
]
