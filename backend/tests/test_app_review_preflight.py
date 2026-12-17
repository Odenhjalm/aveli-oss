import pytest

from app.routes import app_review_diagnostics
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
from app.services.app_review_preflight import (
    AppReviewPolicyEngine,
    AppReviewPreFlightEngine,
    PreFlightReport,
)
from app.services.counterfactual_execution import (
    CounterfactualComparisonDiff,
    CounterfactualResult,
    CounterfactualScenario,
    EntryStateOverride,
    RouterOverrideFlags,
    StoreKitEventInjection,
)


pytestmark = pytest.mark.anyio("asyncio")


def _explanation(
    *,
    flow_id: str = "flow-policy",
    onboarding_completed: bool | None = True,
    membership_active: bool | None = False,
    needs_payment: bool | None = True,
    final_route: str | None = "/checkout/membership",
    purchase_started: bool = True,
    purchase_completed: bool = True,
    verify_requested: bool = True,
    final_verification_status: str = "SUCCESS",
    failure_cluster: str | None = None,
    failure_reason_class: str | None = None,
    stage: str | None = "VALIDATION_RESULT",
    stage_cluster: str | None = None,
    settled: bool = False,
    membership_activated: bool = False,
    include_route_trace: bool = True,
) -> AppReviewExplanation:
    route_trace = AppReviewRouteDecisionTrace(
        flow_id=flow_id,
        input_state={
            "onboarding_completed": onboarding_completed,
            "membership_active": membership_active,
            "needs_payment": needs_payment,
        },
        evaluated_conditions=[
            {"condition": "onboarding_completed", "result": onboarding_completed},
            {"condition": "membership_active", "result": membership_active},
            {"condition": "needs_payment", "result": needs_payment},
        ],
        decision_path=[f"route={final_route}"],
        final_route=final_route,
        decision_reason_class="policy_test_route",
        timestamp="2026-06-14T10:00:01+00:00",
    )
    stage_timeline = []
    if stage is not None:
        stage_timeline.append(
            AppReviewAppleStageEvent(
                timestamp="2026-06-14T10:00:05+00:00",
                stage=stage,
                event_type="apple_iap_verify_stage",
                source="backend",
                status_class=(
                    "failure" if final_verification_status == "FAILED" else "success"
                ),
                success=final_verification_status == "SUCCESS",
                failure_cluster=stage_cluster,
                failure_reason_class=failure_reason_class,
            )
        )
    return AppReviewExplanation(
        identity=AppReviewIdentity(
            flow_id=flow_id,
            created_at="2026-06-14T10:00:01+00:00",
            environment="sandbox",
        ),
        entry_state_summary=AppReviewEntryStateSummary(
            onboarding_completed=onboarding_completed,
            membership_active=membership_active,
            needs_payment=needs_payment,
            resolved_initial_route=final_route,
        ),
        router_decision_chain=[route_trace] if include_route_trace else [],
        final_route=final_route,
        decision_reason_class="policy_test_route",
        storekit_lifecycle_summary=AppReviewStoreKitLifecycleSummary(
            product_id="org.example.membership.monthly",
            purchase_started=purchase_started,
            purchase_completed=purchase_completed,
            verify_requested=verify_requested,
        ),
        apple_verification_breakdown=AppReviewAppleVerificationBreakdown(
            stage_timeline=stage_timeline,
            final_verification_status=final_verification_status,
            failure_cluster=failure_cluster,
            failure_reason_class=failure_reason_class,
        ),
        settlement_outcome=AppReviewSettlementOutcome(
            settled=settled,
            membership_activated=membership_activated,
            settlement_event_id="settlement-1" if settled else None,
        ),
    )


def test_policy_missing_verification_step_fails() -> None:
    result = AppReviewPolicyEngine().evaluate(
        _explanation(purchase_started=True, verify_requested=False)
    )

    assert result.status == "FAIL"
    assert "missing_verification_step" in result.reason_codes


def test_policy_unclassified_apple_failure_fails() -> None:
    result = AppReviewPolicyEngine().evaluate(
        _explanation(
            final_verification_status="FAILED",
            failure_cluster=None,
            stage="FAILED",
            stage_cluster=None,
            failure_reason_class=None,
        )
    )

    assert result.status == "FAIL"
    assert "unclassified_apple_failure" in result.reason_codes
    assert "failed_stage_without_cluster" in result.reason_codes


def test_policy_settlement_without_successful_verification_fails() -> None:
    result = AppReviewPolicyEngine().evaluate(
        _explanation(
            final_verification_status="FAILED",
            failure_cluster="APPLE_REJECTED",
            stage="FAILED",
            stage_cluster="APPLE_REJECTED",
            failure_reason_class="apple_response_failed",
            settled=True,
        )
    )

    assert result.status == "FAIL"
    assert "settlement_without_successful_verification" in result.reason_codes


def test_policy_invalid_payment_routing_fails() -> None:
    result = AppReviewPolicyEngine().evaluate(
        _explanation(needs_payment=True, final_route="/home")
    )

    assert result.status == "FAIL"
    assert "invalid_payment_routing" in result.reason_codes


def test_policy_unauthorized_home_access_fails() -> None:
    result = AppReviewPolicyEngine().evaluate(
        _explanation(
            onboarding_completed=False, needs_payment=False, final_route="/home"
        )
    )

    assert result.status == "FAIL"
    assert "unauthorized_home_access" in result.reason_codes


def test_policy_missing_router_chain_fails_completeness() -> None:
    result = AppReviewPolicyEngine().evaluate(_explanation(include_route_trace=False))

    assert result.status == "FAIL"
    assert "missing_router_decision_chain" in result.reason_codes


def test_policy_counterfactual_no_difference_warns() -> None:
    explanation = _explanation(needs_payment=False, final_route="/home")
    counterfactual = CounterfactualResult(
        scenario_id="scenario-no-diff",
        baseline_flow_id="baseline-flow",
        synthetic_flow_id="synthetic-flow-no-diff",
        baseline_explanation=explanation,
        counterfactual_explanation=explanation,
        comparison_diff=CounterfactualComparisonDiff(
            route_changes={},
            storekit_changes={},
            apple_verification_changes={},
            settlement_differences={},
            failure_cluster_changes={},
        ),
        deterministic_pass=True,
    )

    result = AppReviewPolicyEngine().evaluate(
        explanation,
        counterfactual_result=counterfactual,
    )

    assert result.status == "WARN"
    assert result.reason_codes == ["counterfactual_no_difference"]


def test_preflight_report_is_deterministic_for_same_flow() -> None:
    explanation = _explanation(
        flow_id="flow-preflight-pass",
        needs_payment=False,
        final_route="/home",
        settled=True,
        membership_activated=True,
    )

    class FakeExplanationEngine:
        def build_explanation(self, flow_id: str):
            assert flow_id == "flow-preflight-pass"
            return explanation

    engine = AppReviewPreFlightEngine(explanation_engine=FakeExplanationEngine())

    first = engine.run_preflight(flow_id="flow-preflight-pass").model_dump(mode="json")
    second = engine.run_preflight(flow_id="flow-preflight-pass").model_dump(mode="json")

    assert first == second
    assert first["policy_result"]["status"] == "PASS"
    assert first["reason_codes"] == []


def test_preflight_counterfactual_reports_failure() -> None:
    scenario = CounterfactualScenario(
        scenario_id="scenario-invalid-route",
        entry_state=EntryStateOverride(
            onboarding_completed=True,
            membership_active=False,
            needs_payment=True,
        ),
        router=RouterOverrideFlags(force_route="/home"),
        storekit=StoreKitEventInjection(
            purchase_started=True,
            purchase_completed=True,
            verify_called=True,
        ),
    )

    report = AppReviewPreFlightEngine().run_preflight(
        flow_id="baseline-flow",
        scenario=scenario,
    )

    assert report.scenario_id == "scenario-invalid-route"
    assert report.counterfactual_result is not None
    assert report.policy_result.status == "FAIL"
    assert "invalid_payment_routing" in report.reason_codes


async def test_preflight_endpoint_returns_policy_report(
    async_client,
    monkeypatch,
) -> None:
    explanation = _explanation(
        flow_id="flow-endpoint", needs_payment=False, final_route="/home"
    )
    report = PreFlightReport(
        flow_id="flow-endpoint",
        scenario_id=None,
        explanation=explanation,
        counterfactual_result=None,
        policy_result=AppReviewPolicyEngine().evaluate(explanation),
        policy_version_used="app_review_policy_v1",
        cache_hit=True,
        drift_risk_assessment=None,
        violations=[],
        reason_codes=[],
        recommendation="Ready for App Review pre-flight policy gate.",
    )

    class FakePreFlightEngine:
        def run_preflight(self, *, flow_id=None, scenario=None):
            assert flow_id == "flow-endpoint"
            assert scenario is None
            return report

    monkeypatch.setattr(
        app_review_diagnostics,
        "AppReviewPreFlightEngine",
        FakePreFlightEngine,
    )

    first = await async_client.get("/flow/flow-endpoint/preflight")
    second = await async_client.get("/flow/flow-endpoint/preflight")

    assert first.status_code == 200
    assert first.json() == second.json()
    assert first.json()["policy_result"]["status"] == "PASS"


async def test_preflight_simulate_endpoint_accepts_scenario(
    async_client,
    monkeypatch,
) -> None:
    explanation = _explanation(
        flow_id="synthetic-flow", final_verification_status="FAILED"
    )
    policy_result = AppReviewPolicyEngine().evaluate(explanation)
    report = PreFlightReport(
        flow_id="synthetic-flow",
        scenario_id="scenario-endpoint",
        explanation=explanation,
        counterfactual_result=None,
        policy_result=policy_result,
        policy_version_used="app_review_policy_v1",
        cache_hit=True,
        drift_risk_assessment=None,
        violations=policy_result.violations,
        reason_codes=policy_result.reason_codes,
        recommendation="Resolve policy violations before App Review submission.",
    )

    class FakePreFlightEngine:
        def run_preflight(self, *, flow_id=None, scenario=None):
            assert flow_id == "baseline-flow"
            assert scenario.scenario_id == "scenario-endpoint"
            return report

    monkeypatch.setattr(
        app_review_diagnostics,
        "AppReviewPreFlightEngine",
        FakePreFlightEngine,
    )

    response = await async_client.post(
        "/flow/baseline-flow/preflight-simulate",
        json={
            "scenario_id": "scenario-endpoint",
            "entry_state": {
                "onboarding_completed": True,
                "membership_active": False,
                "needs_payment": True,
            },
            "router": {"force_route": "/checkout/membership"},
            "storekit": {
                "purchase_started": True,
                "purchase_completed": True,
                "verify_called": True,
            },
            "apple_failure": {"forced_reason_class": "apple_response_failed"},
        },
    )

    assert response.status_code == 200
    assert response.json()["scenario_id"] == "scenario-endpoint"
