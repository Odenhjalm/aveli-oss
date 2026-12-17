from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .app_review_explanation import AppReviewExplanation


@dataclass(frozen=True)
class ExplanationProjectionContract:
    source_of_truth: str = "AppReviewExplanation"
    renderer_shape: str = "explain_to_report"
    no_external_sources: tuple[str, ...] = (
        "database",
        "logs",
        "replay",
        "native_payments",
    )
    no_derivation: tuple[str, ...] = (
        "failure_clusters",
        "routing_decisions",
        "settlement_state",
        "verification_status",
    )


EXPLANATION_PROJECTION_CONTRACT = ExplanationProjectionContract()


def render_report(explain: AppReviewExplanation) -> str:
    lines = [
        "# App Review Diagnostic Report",
        "",
        "## Projection Contract",
        f"- Source of truth: {EXPLANATION_PROJECTION_CONTRACT.source_of_truth}",
        f"- Renderer shape: {EXPLANATION_PROJECTION_CONTRACT.renderer_shape}",
        "- Report semantics: direct field projection only",
        "",
        "## Header",
        f"- Flow ID: {_value(explain.identity.flow_id)}",
        f"- Timestamp range: {_value(explain.identity.created_at)}",
        f"- Environment: {_value(explain.identity.environment)}",
        "",
        "## 1. Entry State",
        f"- onboarding_completed: {_bool_or_unknown(explain.entry_state_summary.onboarding_completed)}",
        f"- membership_active: {_bool_or_unknown(explain.entry_state_summary.membership_active)}",
        f"- needs_payment: {_bool_or_unknown(explain.entry_state_summary.needs_payment)}",
        f"- resolved_initial_route: {_value(explain.entry_state_summary.resolved_initial_route)}",
        "",
        "## 2. Routing Decision Trace",
        *_routing_lines(explain),
        "",
        "## 3. StoreKit Lifecycle",
        f"- product_id: {_value(explain.storekit_lifecycle_summary.product_id)}",
        f"- purchase_started: {_bool_value(explain.storekit_lifecycle_summary.purchase_started)}",
        f"- purchase_completed: {_bool_value(explain.storekit_lifecycle_summary.purchase_completed)}",
        f"- verify_requested: {_bool_value(explain.storekit_lifecycle_summary.verify_requested)}",
        f"- final_verification_status: {explain.apple_verification_breakdown.final_verification_status}",
        "",
        "## 4. Apple Verification Analysis",
        *_apple_lines(explain),
        "",
        "## 5. Settlement Outcome",
        f"- settled: {_bool_value(explain.settlement_outcome.settled)}",
        f"- membership_activated: {_bool_value(explain.settlement_outcome.membership_activated)}",
        "- evidence_source: observability_only",
        "",
        "## 6. Final Summary",
        f"- final_route: {_value(explain.final_route)}",
        f"- decision_reason_class: {_value(explain.decision_reason_class)}",
        f"- final_verification_status: {explain.apple_verification_breakdown.final_verification_status}",
        f"- failure_cluster: {_value(explain.apple_verification_breakdown.failure_cluster)}",
        f"- failure_reason_class: {_value(explain.apple_verification_breakdown.failure_reason_class)}",
        f"- settled: {_bool_value(explain.settlement_outcome.settled)}",
        f"- membership_activated: {_bool_value(explain.settlement_outcome.membership_activated)}",
    ]
    return "\n".join(lines) + "\n"


def render_app_review_diagnostic_report(explanation: AppReviewExplanation) -> str:
    return render_report(explanation)


def _routing_lines(explain: AppReviewExplanation) -> list[str]:
    lines = [
        f"- trace_count: {len(explain.router_decision_chain)}",
        f"- final_route: {_value(explain.final_route)}",
        f"- decision_reason_class: {_value(explain.decision_reason_class)}",
    ]
    for index, trace in enumerate(explain.router_decision_chain, start=1):
        lines.extend(
            [
                f"- trace_{index}.timestamp: {_value(trace.timestamp)}",
                f"- trace_{index}.flow_id: {_value(trace.flow_id)}",
                f"- trace_{index}.input_state: {_json(trace.input_state)}",
                f"- trace_{index}.evaluated_conditions: {_json(trace.evaluated_conditions)}",
                f"- trace_{index}.decision_path: {_json(trace.decision_path)}",
                f"- trace_{index}.final_route: {_value(trace.final_route)}",
                f"- trace_{index}.decision_reason_class: {_value(trace.decision_reason_class)}",
            ]
        )
    return lines


def _apple_lines(explain: AppReviewExplanation) -> list[str]:
    apple = explain.apple_verification_breakdown
    lines = [
        f"- stage_count: {len(apple.stage_timeline)}",
        f"- final_verification_status: {apple.final_verification_status}",
        f"- failure_cluster: {_value(apple.failure_cluster)}",
        f"- failure_reason_class: {_value(apple.failure_reason_class)}",
    ]
    for index, event in enumerate(apple.stage_timeline, start=1):
        lines.extend(
            [
                f"- stage_{index}.timestamp: {_value(event.timestamp)}",
                f"- stage_{index}.stage: {_value(event.stage)}",
                f"- stage_{index}.event_type: {_value(event.event_type)}",
                f"- stage_{index}.source: {_value(event.source)}",
                f"- stage_{index}.status_class: {_value(event.status_class)}",
                f"- stage_{index}.success: {_bool_or_unknown(event.success)}",
                f"- stage_{index}.failure_cluster: {_value(event.failure_cluster)}",
                f"- stage_{index}.failure_reason_class: {_value(event.failure_reason_class)}",
            ]
        )
    return lines


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)


def _bool_value(value: bool) -> str:
    return "true" if value else "false"


def _bool_or_unknown(value: bool | None) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    return "unknown"


def _value(value: object | None) -> str:
    text = str(value or "").strip()
    return text or "unknown"


__all__ = [
    "EXPLANATION_PROJECTION_CONTRACT",
    "ExplanationProjectionContract",
    "render_app_review_diagnostic_report",
    "render_report",
]
