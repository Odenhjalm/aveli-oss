from app.services.app_review_explanation import AppReviewExplanationEngine
from app.services.counterfactual_execution import (
    AppleFailureInjection,
    CounterfactualExecutionEngine,
    CounterfactualScenario,
    EntryStateOverride,
    RouterOverrideFlags,
    StoreKitEventInjection,
)
from app.services.decision_intelligence import replay_flow_from_events


def _baseline_replay(flow_id: str) -> dict:
    return replay_flow_from_events(
        flow_id,
        [
            {
                "event_name": "routing.route_decision_trace",
                "category": "ROUTING",
                "data": {
                    "flow_id": flow_id,
                    "source": "frontend",
                    "event_type": "route_decision_trace",
                    "timestamp": "2026-06-14T10:00:01+00:00",
                    "input_state": {
                        "onboarding_completed": True,
                        "membership_active": True,
                        "needs_payment": False,
                    },
                    "decision_path": ["route=/home"],
                    "final_route": "/home",
                    "decision_reason_class": "membership_active_home",
                },
            },
            {
                "event_name": "payment.storekit.purchase_started",
                "category": "PAYMENT",
                "data": {
                    "flow_id": flow_id,
                    "source": "frontend",
                    "stage": "RECEIVED",
                    "event_type": "purchase_started",
                    "timestamp": "2026-06-14T10:00:02+00:00",
                    "product_id": "org.example.membership.monthly",
                },
            },
            {
                "event_name": "payment.storekit.purchase_completed",
                "category": "PAYMENT",
                "data": {
                    "flow_id": flow_id,
                    "source": "frontend",
                    "stage": "JWS_PRESENT_CHECK",
                    "event_type": "purchase_completed",
                    "timestamp": "2026-06-14T10:00:03+00:00",
                    "product_id": "org.example.membership.monthly",
                },
            },
            {
                "event_name": "payment.storekit.verify_request_started",
                "category": "PAYMENT",
                "data": {
                    "flow_id": flow_id,
                    "source": "frontend",
                    "stage": "STOREKIT2_VERIFY_CALL",
                    "event_type": "verify_request_started",
                    "timestamp": "2026-06-14T10:00:04+00:00",
                    "product_id": "org.example.membership.monthly",
                },
            },
            {
                "timestamp": "2026-06-14T10:00:05Z",
                "level": "INFO",
                "logger": "app.apple_iap_verification",
                "event": "apple_iap_verify_stage",
                "message": "APPLE_IAP_VERIFY_STAGE",
                "fields": {
                    "flow_id": flow_id,
                    "source": "backend",
                    "stage": "VALIDATION_RESULT",
                    "event_type": "apple_iap_verify_stage",
                    "timestamp": "2026-06-14T10:00:05+00:00",
                    "environment": "sandbox",
                    "success": True,
                },
            },
            {
                "timestamp": "2026-06-14T10:00:06Z",
                "level": "INFO",
                "logger": "app.apple_iap_verification",
                "event": "apple_iap_verify_stage",
                "message": "APPLE_IAP_VERIFY_STAGE",
                "fields": {
                    "flow_id": flow_id,
                    "source": "backend",
                    "stage": "SETTLEMENT_HANDOFF",
                    "event_type": "apple_iap_verify_stage",
                    "timestamp": "2026-06-14T10:00:06+00:00",
                    "response_status": "settled",
                    "membership_active": True,
                    "settlement_event_id": "settlement-event-1",
                },
            },
        ],
    )


def test_counterfactual_scenario_injection_regenerates_explanation() -> None:
    scenario = CounterfactualScenario(
        scenario_id="scenario-apple-422",
        entry_state=EntryStateOverride(
            onboarding_completed=True,
            membership_active=False,
            needs_payment=True,
        ),
        router=RouterOverrideFlags(force_route="/checkout/membership"),
        storekit=StoreKitEventInjection(
            purchase_started=True,
            purchase_completed=True,
            verify_called=True,
        ),
        apple_failure=AppleFailureInjection(
            force_stage_failure="STOREKIT2_VERIFY_CALL",
            forced_cluster_type="APPLE_REJECTED",
            forced_reason_class="apple_response_failed",
        ),
    )

    result = CounterfactualExecutionEngine().run_counterfactual(scenario)
    explanation = result.counterfactual_explanation

    assert result.scenario_id == "scenario-apple-422"
    assert result.synthetic_flow_id.startswith("synthetic-flow-")
    assert result.deterministic_pass is True
    assert explanation.identity.flow_id == result.synthetic_flow_id
    assert explanation.entry_state_summary.onboarding_completed is True
    assert explanation.entry_state_summary.membership_active is False
    assert explanation.entry_state_summary.needs_payment is True
    assert explanation.final_route == "/checkout/membership"
    assert explanation.storekit_lifecycle_summary.purchase_started is True
    assert explanation.storekit_lifecycle_summary.purchase_completed is True
    assert explanation.storekit_lifecycle_summary.verify_requested is True
    assert (
        explanation.apple_verification_breakdown.final_verification_status == "FAILED"
    )
    assert explanation.apple_verification_breakdown.failure_cluster == "APPLE_REJECTED"
    assert (
        explanation.apple_verification_breakdown.failure_reason_class
        == "apple_response_failed"
    )
    assert explanation.apple_verification_breakdown.stage_timeline[0].stage == (
        "STOREKIT2_VERIFY_CALL"
    )
    assert explanation.settlement_outcome.settled is False


def test_router_condition_flips_are_reflected_without_routing_logic_changes() -> None:
    scenario = CounterfactualScenario(
        scenario_id="scenario-router-flip",
        entry_state=EntryStateOverride(
            onboarding_completed=False,
            membership_active=False,
            needs_payment=True,
        ),
        router=RouterOverrideFlags(
            force_route="/create-profile",
            simulate_condition_flips={"onboarding_completed": True},
        ),
    )

    explanation = (
        CounterfactualExecutionEngine()
        .run_counterfactual(scenario)
        .counterfactual_explanation
    )

    trace = explanation.router_decision_chain[0]
    assert trace.input_state["onboarding_completed"] is True
    assert trace.final_route == "/create-profile"
    assert trace.decision_reason_class == "counterfactual_forced_route"


def test_counterfactual_run_is_deterministic() -> None:
    scenario = CounterfactualScenario(
        entry_state=EntryStateOverride(
            onboarding_completed=True,
            membership_active=False,
            needs_payment=True,
        ),
        router=RouterOverrideFlags(force_route="/checkout/membership"),
        storekit=StoreKitEventInjection(verify_called=True),
        apple_failure=AppleFailureInjection(forced_reason_class="jws_missing"),
    )
    engine = CounterfactualExecutionEngine()

    first = engine.run_counterfactual(scenario).model_dump(mode="json")
    second = engine.run_counterfactual(scenario).model_dump(mode="json")

    assert first == second
    assert first["deterministic_pass"] is True


def test_counterfactual_comparison_reports_structured_diff() -> None:
    baseline_flow_id = "baseline-flow-1"
    baseline_engine = AppReviewExplanationEngine(
        replay_provider=lambda flow_id: _baseline_replay(flow_id)
    )
    scenario = CounterfactualScenario(
        scenario_id="scenario-diff",
        baseline_flow_id=baseline_flow_id,
        entry_state=EntryStateOverride(
            onboarding_completed=True,
            membership_active=False,
            needs_payment=True,
        ),
        router=RouterOverrideFlags(force_route="/checkout/membership"),
        storekit=StoreKitEventInjection(
            purchase_started=True,
            purchase_completed=False,
            verify_called=False,
        ),
        apple_failure=AppleFailureInjection(
            force_stage_failure="JWS_PRESENT_CHECK",
            forced_cluster_type="JWS_MISSING",
            forced_reason_class="jws_missing",
        ),
    )

    result = CounterfactualExecutionEngine(
        baseline_explanation_engine=baseline_engine
    ).run_counterfactual(scenario)
    diff = result.comparison_diff.model_dump(mode="json")

    assert result.baseline_flow_id == baseline_flow_id
    assert result.baseline_explanation is not None
    assert diff["route_changes"]["final_route"] == {
        "baseline": "/home",
        "counterfactual": "/checkout/membership",
    }
    assert (
        diff["storekit_changes"]["storekit_lifecycle_summary"]["baseline"][
            "purchase_completed"
        ]
        is True
    )
    assert (
        diff["storekit_changes"]["storekit_lifecycle_summary"]["counterfactual"][
            "purchase_completed"
        ]
        is False
    )
    assert diff["apple_verification_changes"]["final_verification_status"] == {
        "baseline": "SUCCESS",
        "counterfactual": "FAILED",
    }
    assert (
        diff["settlement_differences"]["settlement_outcome"]["baseline"]["settled"]
        is True
    )
    assert (
        diff["settlement_differences"]["settlement_outcome"]["counterfactual"][
            "settled"
        ]
        is False
    )
    assert diff["failure_cluster_changes"]["failure_cluster"] == {
        "baseline": None,
        "counterfactual": "JWS_MISSING",
    }


def test_counterfactual_engine_is_isolated_from_real_execution_paths(
    monkeypatch,
) -> None:
    from app.observability import log_buffer
    from app.repositories import apple_purchase_evidence
    from app.routes import native_payments
    from app.services import (
        apple_membership_settlement,
        apple_storekit2_verification,
        decision_intelligence,
    )

    def _forbidden(*args, **kwargs):
        raise AssertionError("counterfactual engine touched a real execution path")

    monkeypatch.setattr(log_buffer, "list_events", _forbidden)
    monkeypatch.setattr(decision_intelligence, "replay_flow", _forbidden)
    monkeypatch.setattr(native_payments, "verify_apple_iap_purchase", _forbidden)
    monkeypatch.setattr(
        apple_storekit2_verification,
        "verify_apple_storekit2_purchase",
        _forbidden,
    )
    monkeypatch.setattr(
        apple_membership_settlement,
        "settle_verified_apple_membership_purchase",
        _forbidden,
    )
    monkeypatch.setattr(
        apple_purchase_evidence,
        "store_verified_transaction",
        _forbidden,
    )

    scenario = CounterfactualScenario(
        scenario_id="scenario-isolated",
        router=RouterOverrideFlags(force_route="/checkout/membership"),
        storekit=StoreKitEventInjection(verify_called=True),
        apple_failure=AppleFailureInjection(forced_reason_class="jws_missing"),
    )

    result = CounterfactualExecutionEngine().run_counterfactual(scenario)

    assert (
        result.counterfactual_explanation.identity.flow_id == result.synthetic_flow_id
    )
    assert result.deterministic_pass is True
