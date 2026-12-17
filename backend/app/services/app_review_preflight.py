from __future__ import annotations

from hashlib import sha256
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from .app_review_audit_store import (
    IndexedObservabilityEventStore,
    get_default_audit_event_store,
)
from .app_review_cache import ExplanationCache, get_default_explanation_cache
from .app_review_drift import AppleReviewDriftDetector, DriftReport, PolicyResultHistory
from .app_review_explanation import AppReviewExplanation, AppReviewExplanationEngine
from .app_review_policy_versioning import PolicyVersion, get_active_policy_version
from .counterfactual_execution import (
    CounterfactualExecutionEngine,
    CounterfactualResult,
    CounterfactualScenario,
)

PolicyStatus = Literal["PASS", "FAIL", "WARN"]
ViolationSeverity = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
ViolationSourceLayer = Literal[
    "routing",
    "storekit",
    "apple",
    "explanation",
    "counterfactual",
]


class Violation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    description: str
    severity: ViolationSeverity
    source_layer: ViolationSourceLayer


class PolicyEvaluationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_version_id: str
    evaluation_timestamp: str
    evaluation_context_hash: str
    cache_hit: bool
    status: PolicyStatus
    violations: list[Violation]
    reason_codes: list[str]


class PreFlightReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    flow_id: str | None
    scenario_id: str | None
    explanation: AppReviewExplanation
    counterfactual_result: CounterfactualResult | None
    policy_result: PolicyEvaluationResult
    policy_version_used: str
    cache_hit: bool
    drift_risk_assessment: DriftReport | None = None
    violations: list[Violation]
    reason_codes: list[str]
    recommendation: str


class AppReviewPolicyEngine:
    def __init__(
        self,
        *,
        policy_version: PolicyVersion | None = None,
        cache: ExplanationCache | None = None,
        use_cache: bool = True,
    ) -> None:
        self._policy_version = policy_version
        self._cache = cache or get_default_explanation_cache()
        self._use_cache = use_cache

    def evaluate(
        self,
        explanation: AppReviewExplanation,
        counterfactual_result: CounterfactualResult | None = None,
        *,
        policy_version: PolicyVersion | None = None,
    ) -> PolicyEvaluationResult:
        active_policy_version = (
            policy_version or self._policy_version or get_active_policy_version()
        )
        evaluation_timestamp = _evaluation_timestamp(explanation)
        evaluation_context_hash = _evaluation_context_hash(
            explanation=explanation,
            counterfactual_result=counterfactual_result,
            policy_version=active_policy_version,
        )
        if self._use_cache:
            cached = self._cache.get_policy_result(evaluation_context_hash)
            if cached is not None:
                return cached.model_copy(update={"cache_hit": True})

        violations = [
            *_iap_validation_violations(explanation),
            *_routing_consistency_violations(explanation),
            *_explanation_completeness_violations(explanation),
            *_counterfactual_validation_violations(counterfactual_result),
        ]
        result = PolicyEvaluationResult(
            policy_version_id=active_policy_version.policy_version_id,
            evaluation_timestamp=evaluation_timestamp,
            evaluation_context_hash=evaluation_context_hash,
            cache_hit=self._use_cache,
            status=_policy_status(violations),
            violations=violations,
            reason_codes=[violation.rule_id for violation in violations],
        )
        if self._use_cache:
            self._cache.set_policy_result(evaluation_context_hash, result)
        return result


class AppReviewPreFlightEngine:
    def __init__(
        self,
        *,
        explanation_engine: AppReviewExplanationEngine | None = None,
        counterfactual_engine: CounterfactualExecutionEngine | None = None,
        policy_engine: AppReviewPolicyEngine | None = None,
        policy_version: PolicyVersion | None = None,
        cache: ExplanationCache | None = None,
        audit_event_store: IndexedObservabilityEventStore | None = None,
        drift_detector: AppleReviewDriftDetector | None = None,
        policy_result_history: list[PolicyResultHistory] | None = None,
        use_cache: bool = True,
    ) -> None:
        self._cache = cache or get_default_explanation_cache()
        self._audit_event_store = audit_event_store or get_default_audit_event_store()
        self._policy_version = policy_version or get_active_policy_version()
        self._use_cache = use_cache
        self._explanation_engine = explanation_engine or AppReviewExplanationEngine()
        self._counterfactual_engine = (
            counterfactual_engine or CounterfactualExecutionEngine()
        )
        self._policy_engine = policy_engine or AppReviewPolicyEngine(
            policy_version=self._policy_version,
            cache=self._cache,
            use_cache=use_cache,
        )
        self._drift_detector = drift_detector or AppleReviewDriftDetector()
        self._policy_result_history = policy_result_history or []

    def run_preflight(
        self,
        *,
        flow_id: str | None = None,
        scenario: CounterfactualScenario | None = None,
    ) -> PreFlightReport:
        normalized_flow_id = _normalized_text(flow_id)
        preflight_revision = (
            self._audit_event_store.revision_for_flow(normalized_flow_id)
            if normalized_flow_id
            else 0
        )
        if scenario is None and normalized_flow_id and self._use_cache:
            cached = self._cache.get_preflight_report(
                normalized_flow_id,
                policy_version_id=self._policy_version.policy_version_id,
                revision=preflight_revision,
            )
            if cached is not None:
                return cached.model_copy(update={"cache_hit": True})

        if scenario is not None:
            active_scenario = scenario
            if normalized_flow_id and not _normalized_text(scenario.baseline_flow_id):
                active_scenario = scenario.model_copy(
                    update={"baseline_flow_id": normalized_flow_id}
                )
            counterfactual_result = self._counterfactual_engine.run_counterfactual(
                active_scenario
            )
            explanation = counterfactual_result.counterfactual_explanation
            report_flow_id = counterfactual_result.synthetic_flow_id
            scenario_id = counterfactual_result.scenario_id
        else:
            if not normalized_flow_id:
                raise ValueError("flow_id is required when scenario is not provided")
            counterfactual_result = None
            explanation = self._explanation_engine.build_explanation(normalized_flow_id)
            report_flow_id = normalized_flow_id
            scenario_id = None

        policy_result = self._policy_engine.evaluate(
            explanation,
            counterfactual_result=counterfactual_result,
            policy_version=self._policy_version,
        )
        drift_report = (
            self._drift_detector.detect_drift(
                explanation,
                self._policy_result_history,
                current_status=policy_result.status,
                current_reason_codes=policy_result.reason_codes,
            )
            if self._policy_result_history
            else None
        )
        report = PreFlightReport(
            flow_id=report_flow_id,
            scenario_id=scenario_id,
            explanation=explanation,
            counterfactual_result=counterfactual_result,
            policy_result=policy_result,
            policy_version_used=self._policy_version.policy_version_id,
            cache_hit=policy_result.cache_hit,
            drift_risk_assessment=drift_report,
            violations=policy_result.violations,
            reason_codes=policy_result.reason_codes,
            recommendation=_recommendation(policy_result.status),
        )
        if (
            scenario is None
            and report_flow_id
            and self._use_cache
            and normalized_flow_id
        ):
            self._cache.set_preflight_report(
                report_flow_id,
                policy_version_id=self._policy_version.policy_version_id,
                revision=preflight_revision,
                report=report,
            )
        return report


def _iap_validation_violations(explanation: AppReviewExplanation) -> list[Violation]:
    violations: list[Violation] = []
    storekit = explanation.storekit_lifecycle_summary
    apple = explanation.apple_verification_breakdown
    if storekit.purchase_started and not storekit.verify_requested:
        violations.append(
            _violation(
                "missing_verification_step",
                "Purchase started but no verification request was observed.",
                "CRITICAL",
                "storekit",
            )
        )
    if apple.final_verification_status == "FAILED" and not apple.failure_cluster:
        violations.append(
            _violation(
                "unclassified_apple_failure",
                "Apple verification failed without a failure cluster.",
                "CRITICAL",
                "apple",
            )
        )
    for event in apple.stage_timeline:
        if event.stage in {"FAILED", "VERIFY_FAILURE"} and not (
            event.failure_cluster or apple.failure_cluster
        ):
            violations.append(
                _violation(
                    "failed_stage_without_cluster",
                    "Apple verification failure stage without a failure cluster.",
                    "CRITICAL",
                    "apple",
                )
            )
            break
    if (
        explanation.settlement_outcome.settled
        and apple.final_verification_status != "SUCCESS"
    ):
        violations.append(
            _violation(
                "settlement_without_successful_verification",
                "Settlement was observed without successful Apple verification.",
                "CRITICAL",
                "apple",
            )
        )
    return violations


def _routing_consistency_violations(
    explanation: AppReviewExplanation,
) -> list[Violation]:
    violations: list[Violation] = []
    entry = explanation.entry_state_summary
    route = _normalized_text(explanation.final_route)
    if entry.needs_payment is True and not _is_checkout_route(route):
        violations.append(
            _violation(
                "invalid_payment_routing",
                "Entry state requires payment but final route is not checkout.",
                "HIGH",
                "routing",
            )
        )
    if entry.onboarding_completed is False and route == "/home":
        violations.append(
            _violation(
                "unauthorized_home_access",
                "Onboarding is incomplete but final route is home.",
                "CRITICAL",
                "routing",
            )
        )
    return violations


def _explanation_completeness_violations(
    explanation: AppReviewExplanation,
) -> list[Violation]:
    violations: list[Violation] = []
    entry = explanation.entry_state_summary
    if (
        entry.onboarding_completed is None
        and entry.membership_active is None
        and entry.needs_payment is None
        and entry.resolved_initial_route is None
    ):
        violations.append(
            _violation(
                "missing_entry_state_summary",
                "Entry state summary has no observed fields.",
                "HIGH",
                "explanation",
            )
        )
    if not explanation.router_decision_chain:
        violations.append(
            _violation(
                "missing_router_decision_chain",
                "Router decision chain is missing.",
                "HIGH",
                "explanation",
            )
        )
    if explanation.apple_verification_breakdown is None:
        violations.append(
            _violation(
                "missing_apple_verification_breakdown",
                "Apple verification breakdown is missing.",
                "HIGH",
                "explanation",
            )
        )
    return violations


def _counterfactual_validation_violations(
    counterfactual_result: CounterfactualResult | None,
) -> list[Violation]:
    if counterfactual_result is None:
        return []
    diff = counterfactual_result.comparison_diff.model_dump(mode="json")
    if any(bool(value) for value in diff.values()):
        return []
    return [
        _violation(
            "counterfactual_no_difference",
            "Counterfactual scenario produced no comparison differences.",
            "MEDIUM",
            "counterfactual",
        )
    ]


def _policy_status(violations: list[Violation]) -> PolicyStatus:
    if any(violation.severity in {"HIGH", "CRITICAL"} for violation in violations):
        return "FAIL"
    if violations:
        return "WARN"
    return "PASS"


def _recommendation(status: PolicyStatus) -> str:
    if status == "PASS":
        return "Ready for App Review pre-flight policy gate."
    if status == "WARN":
        return "Review warnings before App Review submission."
    return "Resolve policy violations before App Review submission."


def _violation(
    rule_id: str,
    description: str,
    severity: ViolationSeverity,
    source_layer: ViolationSourceLayer,
) -> Violation:
    return Violation(
        rule_id=rule_id,
        description=description,
        severity=severity,
        source_layer=source_layer,
    )


def _is_checkout_route(route: str | None) -> bool:
    return bool(
        route and (route == "/checkout/membership" or route.startswith("/checkout"))
    )


def _normalized_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _evaluation_timestamp(explanation: AppReviewExplanation) -> str:
    return explanation.identity.created_at or "1970-01-01T00:00:00+00:00"


def _evaluation_context_hash(
    *,
    explanation: AppReviewExplanation,
    counterfactual_result: CounterfactualResult | None,
    policy_version: PolicyVersion,
) -> str:
    payload = {
        "counterfactual_result": (
            counterfactual_result.model_dump(mode="json")
            if counterfactual_result is not None
            else None
        ),
        "explanation": explanation.model_dump(mode="json"),
        "policy_version": policy_version.model_dump(mode="json"),
    }
    return sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)


__all__ = [
    "AppReviewPolicyEngine",
    "AppReviewPreFlightEngine",
    "PolicyEvaluationResult",
    "PreFlightReport",
    "Violation",
]
