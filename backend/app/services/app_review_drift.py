from __future__ import annotations

from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .app_review_explanation import AppReviewExplanation

DriftSeverity = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
DriftRecommendation = Literal["stable", "review policy", "urgent update required"]


class PolicyResultHistory(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    flow_id: str
    policy_version_id: str
    evaluation_context_hash: str
    status: Literal["PASS", "FAIL", "WARN"]
    reason_codes: list[str] = Field(default_factory=list)
    failure_cluster: str | None = None


class DriftReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    drift_detected: bool
    affected_flows_count: int
    affected_rules: list[str]
    severity: DriftSeverity
    explanation_delta_summary: list[str]


class GlobalDriftAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    drift_detected: bool
    reports: list[DriftReport]
    policy_stability_score: float
    recommendation: DriftRecommendation


class AppleReviewDriftDetector:
    def detect_drift(
        self,
        explanation: AppReviewExplanation,
        policy_result_history: list[PolicyResultHistory],
        *,
        current_status: Literal["PASS", "FAIL", "WARN"] | None = None,
        current_reason_codes: list[str] | None = None,
    ) -> DriftReport:
        flow_id = explanation.identity.flow_id
        current_status = current_status or _status_from_explanation(explanation)
        current_reason_codes = sorted(set(current_reason_codes or []))
        current_cluster = explanation.apple_verification_breakdown.failure_cluster
        related_history = [
            item for item in policy_result_history if item.flow_id == flow_id
        ]
        affected_rules: set[str] = set()
        delta_summary: list[str] = []
        affected_flows: set[str] = set()

        for item in related_history:
            if item.status != current_status:
                affected_flows.add(item.flow_id)
                affected_rules.update(item.reason_codes)
                affected_rules.update(current_reason_codes)
                delta_summary.append(
                    f"{item.flow_id}: status {item.status}->{current_status}"
                )
            historical_rules = set(item.reason_codes)
            current_rules = set(current_reason_codes)
            if historical_rules != current_rules:
                affected_flows.add(item.flow_id)
                affected_rules.update(
                    historical_rules.symmetric_difference(current_rules)
                )
                delta_summary.append(
                    f"{item.flow_id}: rules "
                    f"{sorted(historical_rules)}->{sorted(current_rules)}"
                )
            if item.failure_cluster != current_cluster:
                affected_flows.add(item.flow_id)
                affected_rules.add("failure_cluster_distribution_changed")
                delta_summary.append(
                    f"{item.flow_id}: cluster "
                    f"{item.failure_cluster}->{current_cluster}"
                )

        severity = _severity(
            affected_count=len(affected_flows),
            affected_rules=affected_rules,
            current_status=current_status,
        )
        return DriftReport(
            drift_detected=bool(affected_flows),
            affected_flows_count=len(affected_flows),
            affected_rules=sorted(affected_rules),
            severity=severity,
            explanation_delta_summary=delta_summary,
        )

    def run_drift_analysis(
        self,
        reports: list[DriftReport] | None = None,
    ) -> GlobalDriftAnalysis:
        reports = reports or []
        drift_reports = [report for report in reports if report.drift_detected]
        total = len(reports)
        stable_count = total - len(drift_reports)
        score = 1.0 if total == 0 else round(stable_count / total, 4)
        recommendation = _recommendation(drift_reports, score)
        return GlobalDriftAnalysis(
            drift_detected=bool(drift_reports),
            reports=reports,
            policy_stability_score=score,
            recommendation=recommendation,
        )


def run_drift_analysis(
    reports: list[DriftReport] | None = None,
) -> GlobalDriftAnalysis:
    return AppleReviewDriftDetector().run_drift_analysis(reports)


def _status_from_explanation(
    explanation: AppReviewExplanation,
) -> Literal["PASS", "FAIL", "WARN"]:
    apple = explanation.apple_verification_breakdown
    if apple.final_verification_status == "FAILED":
        return "FAIL"
    if not explanation.router_decision_chain:
        return "WARN"
    return "PASS"


def _severity(
    *,
    affected_count: int,
    affected_rules: set[str],
    current_status: str,
) -> DriftSeverity:
    if affected_count == 0:
        return "LOW"
    if current_status == "FAIL" and affected_count > 1:
        return "CRITICAL"
    if (
        current_status == "FAIL"
        or "failure_cluster_distribution_changed" in affected_rules
    ):
        return "HIGH"
    return "MEDIUM"


def _recommendation(
    drift_reports: list[DriftReport],
    score: float,
) -> DriftRecommendation:
    severities = Counter(report.severity for report in drift_reports)
    if severities.get("CRITICAL") or score < 0.5:
        return "urgent update required"
    if drift_reports or score < 0.9:
        return "review policy"
    return "stable"


__all__ = [
    "AppleReviewDriftDetector",
    "DriftReport",
    "GlobalDriftAnalysis",
    "PolicyResultHistory",
    "run_drift_analysis",
]
