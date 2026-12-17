import pytest

from app.services.app_review_audit_store import (
    ImmutableAuditViolation,
    IndexedObservabilityEventStore,
)
from app.services.app_review_cache import ExplanationCache
from app.services.app_review_drift import (
    AppleReviewDriftDetector,
    PolicyResultHistory,
    run_drift_analysis,
)
from app.services.app_review_explanation import (
    AppReviewAppleStageEvent,
    AppReviewAppleVerificationBreakdown,
    AppReviewEntryStateSummary,
    AppReviewExplanation,
    AppReviewIdentity,
    AppReviewRouteDecisionTrace,
    AppReviewSettlementOutcome,
    AppReviewStoreKitLifecycleSummary,
)
from app.services.app_review_policy_versioning import (
    PolicyVersion,
    PolicyVersionRegistry,
    default_policy_version,
    ruleset_hash,
)
from app.services.app_review_preflight import (
    AppReviewPolicyEngine,
    AppReviewPreFlightEngine,
)
from app.services.decision_intelligence import replay_flow


def _policy_version(version_id: str, *, active: bool = False) -> PolicyVersion:
    return PolicyVersion(
        policy_version_id=version_id,
        created_at="2026-06-14T00:00:00+00:00",
        active=active,
        ruleset_hash=ruleset_hash(["rule-a", version_id]),
        description=f"{version_id} test policy",
    )


def _explanation(
    *,
    flow_id: str = "flow-hardening",
    final_status: str = "SUCCESS",
    failure_cluster: str | None = None,
    reason_codes_route: str = "/home",
    needs_payment: bool = False,
) -> AppReviewExplanation:
    return AppReviewExplanation(
        identity=AppReviewIdentity(
            flow_id=flow_id,
            created_at="2026-06-14T10:00:01+00:00",
            environment="sandbox",
        ),
        entry_state_summary=AppReviewEntryStateSummary(
            onboarding_completed=True,
            membership_active=not needs_payment,
            needs_payment=needs_payment,
            resolved_initial_route=reason_codes_route,
        ),
        router_decision_chain=[
            AppReviewRouteDecisionTrace(
                flow_id=flow_id,
                input_state={
                    "onboarding_completed": True,
                    "membership_active": not needs_payment,
                    "needs_payment": needs_payment,
                },
                evaluated_conditions=[
                    {"condition": "needs_payment", "result": needs_payment}
                ],
                decision_path=[f"route={reason_codes_route}"],
                final_route=reason_codes_route,
                decision_reason_class="hardening_test_route",
                timestamp="2026-06-14T10:00:01+00:00",
            )
        ],
        final_route=reason_codes_route,
        decision_reason_class="hardening_test_route",
        storekit_lifecycle_summary=AppReviewStoreKitLifecycleSummary(
            product_id="org.example.membership.monthly",
            purchase_started=True,
            purchase_completed=True,
            verify_requested=True,
        ),
        apple_verification_breakdown=AppReviewAppleVerificationBreakdown(
            stage_timeline=[
                AppReviewAppleStageEvent(
                    timestamp="2026-06-14T10:00:05+00:00",
                    stage="FAILED" if final_status == "FAILED" else "VALIDATION_RESULT",
                    event_type="apple_iap_verify_stage",
                    source="backend",
                    status_class="failure" if final_status == "FAILED" else "success",
                    success=final_status == "SUCCESS",
                    failure_cluster=failure_cluster,
                    failure_reason_class=(
                        "apple_response_failed" if final_status == "FAILED" else None
                    ),
                )
            ],
            final_verification_status=final_status,
            failure_cluster=failure_cluster,
            failure_reason_class=(
                "apple_response_failed" if final_status == "FAILED" else None
            ),
        ),
        settlement_outcome=AppReviewSettlementOutcome(
            settled=False,
            membership_activated=False,
            settlement_event_id=None,
        ),
    )


def test_policy_version_switching_preserves_historical_consistency() -> None:
    registry = PolicyVersionRegistry([_policy_version("policy-v1", active=True)])
    registry.register(_policy_version("policy-v2"))

    v1 = registry.active()
    v1_result = AppReviewPolicyEngine(
        policy_version=v1,
        cache=ExplanationCache(),
    ).evaluate(_explanation())

    v2 = registry.activate("policy-v2")
    v2_result = AppReviewPolicyEngine(
        policy_version=v2,
        cache=ExplanationCache(),
    ).evaluate(_explanation())

    assert v1.policy_version_id == "policy-v1"
    assert v1_result.policy_version_id == "policy-v1"
    assert v2.active is True
    assert registry.get("policy-v1").active is False
    assert v2_result.policy_version_id == "policy-v2"
    assert v1_result.status == v2_result.status == "PASS"
    assert v1_result.evaluation_context_hash != v2_result.evaluation_context_hash


def test_policy_versions_are_immutable() -> None:
    registry = PolicyVersionRegistry([default_policy_version()])
    version = registry.active()

    with pytest.raises(Exception):
        version.description = "mutated"
    with pytest.raises(RuntimeError):
        registry.replace(version)
    with pytest.raises(ValueError):
        registry.register(version)


def test_drift_detector_flags_simulated_rule_change() -> None:
    explanation = _explanation(
        flow_id="flow-drift",
        final_status="FAILED",
        failure_cluster=None,
    )
    current = AppReviewPolicyEngine(cache=ExplanationCache()).evaluate(explanation)
    history = [
        PolicyResultHistory(
            flow_id="flow-drift",
            policy_version_id="policy-v1",
            evaluation_context_hash="historical-hash",
            status="PASS",
            reason_codes=[],
            failure_cluster=None,
        )
    ]

    report = AppleReviewDriftDetector().detect_drift(
        explanation,
        history,
        current_status=current.status,
        current_reason_codes=current.reason_codes,
    )

    assert report.drift_detected is True
    assert report.affected_flows_count == 1
    assert report.severity == "HIGH"
    assert "unclassified_apple_failure" in report.affected_rules
    assert "status PASS->FAIL" in report.explanation_delta_summary[0]


def test_drift_analysis_keeps_unaffected_flows_stable() -> None:
    explanation = _explanation(flow_id="flow-stable")
    current = AppReviewPolicyEngine(cache=ExplanationCache()).evaluate(explanation)
    history = [
        PolicyResultHistory(
            flow_id="flow-stable",
            policy_version_id="policy-v1",
            evaluation_context_hash=current.evaluation_context_hash,
            status=current.status,
            reason_codes=current.reason_codes,
            failure_cluster=None,
        )
    ]

    report = AppleReviewDriftDetector().detect_drift(
        explanation,
        history,
        current_status=current.status,
        current_reason_codes=current.reason_codes,
    )
    analysis = run_drift_analysis([report])

    assert report.drift_detected is False
    assert analysis.drift_detected is False
    assert analysis.policy_stability_score == 1.0
    assert analysis.recommendation == "stable"


def test_preflight_cache_hit_does_not_change_output_and_invalidation_works() -> None:
    cache = ExplanationCache()
    store = IndexedObservabilityEventStore()
    explanation = _explanation(flow_id="flow-cache")

    class FakeExplanationEngine:
        def build_explanation(self, flow_id: str):
            assert flow_id == "flow-cache"
            return explanation

    engine = AppReviewPreFlightEngine(
        explanation_engine=FakeExplanationEngine(),
        cache=cache,
        audit_event_store=store,
    )

    first = engine.run_preflight(flow_id="flow-cache").model_dump(mode="json")
    second = engine.run_preflight(flow_id="flow-cache").model_dump(mode="json")

    assert first == second
    assert first["cache_hit"] is True

    store.append_event(
        {
            "event_name": "routing.route_decision_trace",
            "data": {
                "flow_id": "flow-cache",
                "event_type": "route_decision_trace",
                "timestamp": "2026-06-14T10:00:01+00:00",
                "final_route": "/home",
            },
        }
    )
    after_invalidation = engine.run_preflight(flow_id="flow-cache").model_dump(
        mode="json"
    )

    assert after_invalidation == first


def test_indexed_observability_store_replays_by_flow_without_full_scan(
    monkeypatch,
) -> None:
    from app.observability import log_buffer
    from app.services import decision_intelligence

    store = IndexedObservabilityEventStore()
    event = {
        "event_name": "payment.storekit.verify_request_started",
        "category": "PAYMENT",
        "data": {
            "flow_id": "flow-indexed",
            "source": "frontend",
            "stage": "STOREKIT2_VERIFY_CALL",
            "event_type": "verify_request_started",
            "timestamp": "2026-06-14T10:00:04+00:00",
            "cluster_type": "APPLE_REJECTED",
            "policy_version_id": "policy-indexed",
        },
    }
    store.append_event(event)

    monkeypatch.setattr(
        decision_intelligence, "get_default_audit_event_store", lambda: store
    )

    def _forbidden_scan(*args, **kwargs):
        raise AssertionError("indexed replay fell back to log buffer")

    monkeypatch.setattr(log_buffer, "list_events", _forbidden_scan)

    replay = replay_flow("flow-indexed")

    assert replay["event_count"] == 1
    assert store.list_by_stage("STOREKIT2_VERIFY_CALL")
    assert store.list_by_cluster_type("APPLE_REJECTED")
    assert store.list_by_policy_version("policy-indexed")


def test_immutable_audit_store_rejects_update_delete_and_clear() -> None:
    store = IndexedObservabilityEventStore()
    stored = store.append_event(
        {
            "event_name": "routing.route_decision_trace",
            "data": {
                "flow_id": "flow-immutable",
                "event_type": "route_decision_trace",
                "timestamp": "2026-06-14T10:00:01+00:00",
                "final_route": "/checkout/membership",
            },
        }
    )

    with pytest.raises(ImmutableAuditViolation):
        store.update_event(stored["audit_event_id"], {"final_route": "/home"})
    with pytest.raises(ImmutableAuditViolation):
        store.delete_event(stored["audit_event_id"])
    with pytest.raises(ImmutableAuditViolation):
        store.clear_events()

    assert (
        store.list_by_flow_id("flow-immutable")[0]["audit_event_id"]
        == stored["audit_event_id"]
    )
    assert store.list_route_decisions()
