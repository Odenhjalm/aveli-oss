import pytest
from pydantic import ValidationError

from app.services import app_review_audit_store
from app.services import app_review_explanation as explanation_module
from app.services import app_review_preflight as preflight_module
from app.services import decision_intelligence
from app.services.app_review_explanation import (
    AppReviewAppleVerificationBreakdown,
    AppReviewEntryStateSummary,
    AppReviewExplanation,
    AppReviewIdentity,
    AppReviewRouteDecisionTrace,
    AppReviewSettlementOutcome,
    AppReviewStoreKitLifecycleSummary,
)
from app.services.app_review_preflight import AppReviewPolicyEngine, PreFlightReport
from app.services.canonical_observability_registry import (
    OperatorPanelDataSource,
    OperatorPanelDescriptor,
    ProjectionMappingLayer,
    build_canonical_admin_view,
    build_operator_workload_registry,
)


def _explanation(flow_id: str) -> AppReviewExplanation:
    return AppReviewExplanation(
        identity=AppReviewIdentity(
            flow_id=flow_id,
            created_at="2026-06-14T10:00:00+00:00",
            environment="sandbox",
        ),
        entry_state_summary=AppReviewEntryStateSummary(
            onboarding_completed=True,
            membership_active=True,
            needs_payment=False,
            resolved_initial_route="/home",
        ),
        router_decision_chain=[
            AppReviewRouteDecisionTrace(
                flow_id=flow_id,
                input_state={
                    "onboarding_completed": True,
                    "membership_active": True,
                    "needs_payment": False,
                    "email": "person@example.com",
                    "receipt_token": "raw-receipt-token",
                },
                evaluated_conditions=[
                    {
                        "condition": "can_enter_app",
                        "result": True,
                        "raw_jws": "raw-jws-token",
                    }
                ],
                decision_path=["can_enter_app=true", "route=/home"],
                final_route="/home",
                decision_reason_class="can_enter_app",
                timestamp="2026-06-14T10:00:00+00:00",
            )
        ],
        final_route="/home",
        decision_reason_class="can_enter_app",
        storekit_lifecycle_summary=AppReviewStoreKitLifecycleSummary(
            product_id="org.example.membership.monthly",
            purchase_started=True,
            purchase_completed=True,
            verify_requested=True,
        ),
        apple_verification_breakdown=AppReviewAppleVerificationBreakdown(
            stage_timeline=[],
            final_verification_status="SUCCESS",
            failure_cluster=None,
            failure_reason_class=None,
        ),
        settlement_outcome=AppReviewSettlementOutcome(
            settled=True,
            membership_activated=True,
            settlement_event_id="settlement-1",
        ),
    )


def test_projection_mapping_layer_is_reference_only() -> None:
    registry = ProjectionMappingLayer().resolve("flow-registry")
    payload = registry.model_dump(mode="json")

    assert payload["schema_version"] == "canonical_observability_registry_v1"
    assert payload["authority_note"] == "reference_only_no_truth_computation"
    assert payload["entry_state_projection_ref"]["symbol"] == "build_entry_state"
    assert payload["flow_explanation_projection_ref"]["lookup"] == {
        "flow_id": "flow-registry"
    }
    assert payload["counterfactual_projection_ref"]["unresolved_reason"] == (
        "requires an explicit CounterfactualScenario"
    )
    assert payload["counterfactual_projection_ref"]["suggested_next_tool"] == (
        "POST /flow/flow-registry/preflight-simulate"
    )
    assert payload["media_projection_ref"]["suggested_next_tool"] == (
        "MCP media_control_plane.validate_runtime_projection"
    )
    assert "membership_active" not in str(payload)
    assert "settled" not in str(payload)


def test_operator_workload_registry_is_descriptive_phase_one_only() -> None:
    registry = build_operator_workload_registry()
    payload = registry.model_dump(mode="json")

    assert payload["schema_version"] == "operator_workload_registry_v1"
    assert payload["authority_note"] == "workload_registry_only_no_execution"
    assert payload["observatory_runtime_note"] == (
        "extends_existing_canonical_observability_registry"
    )
    assert payload["mutation_authority_note"] == (
        "execution_remains_owned_by_operator_routes_admin_ops_and_domain_services"
    )
    assert payload["panel_registry"]["schema_version"] == "operator_panel_registry_v1"
    assert payload["panel_registry"]["authority_note"] == (
        "panel_registry_only_no_execution"
    )

    workload_ids = {item["workload_id"] for item in payload["workloads"]}
    assert workload_ids == {
        "operator.account_deletion",
        "operator.invitation_deliverability",
        "operator.invitation_membership_retirement",
        "operator.storekit_matrix",
        "operator.storekit_mapping_planner",
        "operator.canonical_family_offer.commerce_inventory",
        "operator.canonical_family_offer.ratification",
        "operator.canonical_family_offer.preparation_plan",
        "operator.commerce_repair",
    }
    assert "operator.invitation_recreation" not in workload_ids

    account_deletion = next(
        item
        for item in payload["workloads"]
        if item["workload_id"] == "operator.account_deletion"
    )
    assert account_deletion["execute_supported"] is True
    assert account_deletion["ownership_reference"]["reference_kind"] == "route"
    assert account_deletion["ownership_reference"]["authority_note"] == (
        "reference_only"
    )

    commerce_repair = next(
        item
        for item in payload["workloads"]
        if item["workload_id"] == "operator.commerce_repair"
    )
    assert commerce_repair["status"] == "service_only"
    assert commerce_repair["backing_route"] is None
    assert commerce_repair["execute_supported"] is False

    family_offer_inventory = next(
        item
        for item in payload["workloads"]
        if item["workload_id"] == "operator.canonical_family_offer.commerce_inventory"
    )
    assert family_offer_inventory["status"] == "read_only"
    assert family_offer_inventory["backing_route"] == (
        "/operator/commerce/family-offers/inventory"
    )
    assert family_offer_inventory["execute_supported"] is False
    assert family_offer_inventory["ownership_reference"]["reference_kind"] == "route"

    family_offer_ratification = next(
        item
        for item in payload["workloads"]
        if item["workload_id"] == "operator.canonical_family_offer.ratification"
    )
    assert family_offer_ratification["status"] == "read_only"
    assert family_offer_ratification["backing_route"] == (
        "/operator/commerce/family-offers/ratification"
    )
    assert family_offer_ratification["execute_supported"] is False
    assert family_offer_ratification["ownership_reference"]["reference_kind"] == (
        "route"
    )

    family_offer_preparation_plan = next(
        item
        for item in payload["workloads"]
        if item["workload_id"] == (
            "operator.canonical_family_offer.preparation_plan"
        )
    )
    assert family_offer_preparation_plan["status"] == "ready"
    assert family_offer_preparation_plan["backing_route"] == (
        "/operator/commerce/family-offers/preparation-plan"
    )
    assert family_offer_preparation_plan["dry_run_supported"] is True
    assert family_offer_preparation_plan["execute_supported"] is True
    assert family_offer_preparation_plan["audit_supported"] is True
    assert "execute" in family_offer_preparation_plan["supported_modes"]
    assert family_offer_preparation_plan["ownership_reference"][
        "reference_kind"
    ] == "route"

    panels = payload["panel_registry"]["panels"]
    panel_ids = [item["panel_id"] for item in panels]
    assert len(panel_ids) == len(set(panel_ids))
    for panel in panels:
        assert set(panel["supported_workload_ids"]).issubset(workload_ids)

    panel_by_id = {item["panel_id"]: item for item in panels}
    assert {
        "operator.summary",
        "operator.capability",
        "operator.evidence",
        "operator.invitation_deliverability.evidence",
        "operator.invitation_deliverability.audit_log",
        "operator.invitation_membership_retirement.evidence",
        "operator.invitation_membership_retirement.audit_log",
        "operator.account_deletion.lifecycle",
        "operator.storekit_matrix.apple_product_matrix",
        "operator.canonical_family_offer.commerce_inventory",
        "operator.canonical_family_offer.ratification.candidate_comparison",
        "operator.canonical_family_offer.ratification.canonical_recommendation",
        "operator.canonical_family_offer.preparation_plan.plan",
        "operator.canonical_family_offer.preparation_plan.dependency_graph",
        "operator.canonical_family_offer.preparation_plan.required_actions",
        "operator.canonical_family_offer.preparation_plan.dry_run",
    }.issubset(panel_by_id)

    commerce_inventory_panel = panel_by_id[
        "operator.canonical_family_offer.commerce_inventory"
    ]
    assert commerce_inventory_panel["data_source"]["method"] == "GET"
    assert commerce_inventory_panel["data_source"]["route_template"] == (
        "/operator/commerce/family-offers/inventory"
    )
    assert commerce_inventory_panel["data_source"]["response_contract"] == (
        "canonical_family_offer_commerce_inventory_projection_v1"
    )
    ratification_candidate_panel = panel_by_id[
        "operator.canonical_family_offer.ratification.candidate_comparison"
    ]
    assert ratification_candidate_panel["supported_workload_ids"] == [
        "operator.canonical_family_offer.ratification"
    ]
    assert ratification_candidate_panel["data_source"]["method"] == "GET"
    assert ratification_candidate_panel["data_source"]["route_template"] == (
        "/operator/commerce/family-offers/ratification"
    )
    assert ratification_candidate_panel["data_source"]["response_contract"] == (
        "canonical_family_offer_ratification_projection_v1"
    )
    ratification_recommendation_panel = panel_by_id[
        "operator.canonical_family_offer.ratification.canonical_recommendation"
    ]
    assert ratification_recommendation_panel["supported_workload_ids"] == [
        "operator.canonical_family_offer.ratification"
    ]
    assert ratification_recommendation_panel["data_source"]["method"] == "GET"
    assert ratification_recommendation_panel["data_source"]["route_template"] == (
        "/operator/commerce/family-offers/ratification"
    )
    assert ratification_recommendation_panel["data_source"][
        "response_contract"
    ] == "canonical_family_offer_ratification_projection_v1"
    preparation_plan_panel = panel_by_id[
        "operator.canonical_family_offer.preparation_plan.plan"
    ]
    assert preparation_plan_panel["supported_workload_ids"] == [
        "operator.canonical_family_offer.preparation_plan"
    ]
    assert preparation_plan_panel["panel_type"] == "dry_run"
    assert preparation_plan_panel["data_source"]["method"] == "GET"
    assert preparation_plan_panel["data_source"]["route_template"] == (
        "/operator/commerce/family-offers/preparation-plan"
    )
    assert preparation_plan_panel["data_source"]["response_contract"] == (
        "canonical_family_offer_preparation_plan_projection_v1"
    )
    preparation_dependency_panel = panel_by_id[
        "operator.canonical_family_offer.preparation_plan.dependency_graph"
    ]
    assert preparation_dependency_panel["data_source"]["method"] == "GET"
    assert preparation_dependency_panel["data_source"]["route_template"] == (
        "/operator/commerce/family-offers/preparation-plan"
    )
    preparation_actions_panel = panel_by_id[
        "operator.canonical_family_offer.preparation_plan.required_actions"
    ]
    assert preparation_actions_panel["panel_type"] == "dry_run"
    preparation_dry_run_panel = panel_by_id[
        "operator.canonical_family_offer.preparation_plan.dry_run"
    ]
    assert preparation_dry_run_panel["panel_type"] == "dry_run"
    deliverability = next(
        item
        for item in payload["workloads"]
        if item["workload_id"] == "operator.invitation_deliverability"
    )
    assert deliverability["supported_modes"] == [
        "inspect",
        "dry_run",
        "evidence",
        "audit",
    ]
    assert deliverability["dry_run_supported"] is True
    assert deliverability["execute_supported"] is False
    assert deliverability["evidence_supported"] is True
    assert deliverability["audit_supported"] is True
    assert deliverability["ownership_reference"]["route_path"] == (
        "/operator/invitations/{invitation_id}/deliverability/evidence"
    )

    deliverability_evidence = panel_by_id["operator.invitation_deliverability.evidence"]
    assert deliverability_evidence["supported_workload_ids"] == [
        "operator.invitation_deliverability"
    ]
    assert deliverability_evidence["panel_type"] == "evidence"
    assert deliverability_evidence["data_source"]["kind"] == "route"
    assert deliverability_evidence["data_source"]["method"] == "GET"
    assert deliverability_evidence["data_source"]["route_template"] == (
        "/operator/invitations/{invitation_id}/deliverability/evidence"
    )
    assert deliverability_evidence["data_source"]["required_params"] == [
        "invitation_id"
    ]
    assert deliverability_evidence["data_source"]["response_contract"] == (
        "invitation_deliverability_evidence_projection_v1"
    )
    deliverability_evidence_fields = {
        field
        for section in deliverability_evidence["render_schema"]["sections"]
        for field in section["fields"]
    }
    assert {
        "invitation_id",
        "recipient_email",
        "delivery_state",
        "course_grant_summary.count",
        "dry_run_classification",
        "proposed_mutation.delivery_state",
    }.issubset(deliverability_evidence_fields)

    deliverability_audit = panel_by_id["operator.invitation_deliverability.audit_log"]
    assert deliverability_audit["supported_workload_ids"] == [
        "operator.invitation_deliverability"
    ]
    assert deliverability_audit["panel_type"] == "audit_log"
    assert deliverability_audit["data_source"]["kind"] == "route"
    assert deliverability_audit["data_source"]["method"] == "GET"
    assert deliverability_audit["data_source"]["route_template"] == (
        "/operator/invitations/{invitation_id}/deliverability/audit-log"
    )
    assert deliverability_audit["data_source"]["required_params"] == [
        "invitation_id"
    ]
    assert deliverability_audit["data_source"]["response_contract"] == (
        "invitation_deliverability_audit_projection_v1"
    )
    deliverability_audit_fields = {
        field
        for section in deliverability_audit["render_schema"]["sections"]
        for field in section["fields"]
    }
    assert {
        "lifecycle_events.timestamp",
        "lifecycle_events.event_type",
        "lifecycle_events.previous_delivery_state",
        "lifecycle_events.new_delivery_state",
        "lifecycle_events.repair_reason",
        "lifecycle_events.operator_path",
    }.issubset(deliverability_audit_fields)

    invitation_evidence = panel_by_id[
        "operator.invitation_membership_retirement.evidence"
    ]
    assert invitation_evidence["supported_workload_ids"] == [
        "operator.invitation_membership_retirement"
    ]
    assert invitation_evidence["panel_type"] == "evidence"
    assert invitation_evidence["data_source"]["kind"] == "route"
    assert invitation_evidence["data_source"]["method"] == "GET"
    assert invitation_evidence["data_source"]["route_template"] == (
        "/operator/users/{user_id}/invitation-memberships/"
        "{membership_id}/retirement/evidence"
    )
    assert invitation_evidence["data_source"]["required_params"] == [
        "user_id",
        "membership_id",
    ]
    assert invitation_evidence["data_source"]["response_contract"] == (
        "invitation_membership_retirement_evidence_projection_v1"
    )
    invitation_evidence_fields = {
        field
        for section in invitation_evidence["render_schema"]["sections"]
        for field in section["fields"]
    }
    assert {
        "membership_id",
        "user_id",
        "source",
        "status",
        "dry_run_classification",
        "would_mutate",
        "proposed_mutation.status",
    }.issubset(invitation_evidence_fields)

    invitation_audit = panel_by_id[
        "operator.invitation_membership_retirement.audit_log"
    ]
    assert invitation_audit["supported_workload_ids"] == [
        "operator.invitation_membership_retirement"
    ]
    assert invitation_audit["panel_type"] == "audit_log"
    assert invitation_audit["data_source"]["kind"] == "route"
    assert invitation_audit["data_source"]["method"] == "GET"
    assert invitation_audit["data_source"]["route_template"] == (
        "/operator/users/{user_id}/invitation-memberships/"
        "{membership_id}/retirement/audit-log"
    )
    assert invitation_audit["data_source"]["required_params"] == [
        "user_id",
        "membership_id",
    ]
    assert invitation_audit["data_source"]["response_contract"] == (
        "invitation_membership_retirement_audit_projection_v1"
    )
    invitation_audit_fields = {
        field
        for section in invitation_audit["render_schema"]["sections"]
        for field in section["fields"]
    }
    assert {
        "billing_logs.timestamp",
        "billing_logs.repair_reason",
        "billing_logs.previous_status",
        "billing_logs.new_status",
        "billing_logs.operator_path",
    }.issubset(invitation_audit_fields)

    lifecycle = panel_by_id["operator.account_deletion.lifecycle"]
    assert lifecycle["data_source"]["kind"] == "route"
    assert lifecycle["data_source"]["method"] == "GET"
    assert lifecycle["data_source"]["route_template"] == (
        "/operator/users/{user_id}/deletion/lifecycle"
    )
    assert lifecycle["data_source"]["required_params"] == ["user_id"]
    assert lifecycle["data_source"]["response_contract"] == (
        "account_deletion_lifecycle_projection_v1"
    )
    assert lifecycle["evidence_route"] == (
        "/operator/users/{user_id}/deletion/lifecycle"
    )
    assert lifecycle["disabled_reason"] == (
        "Lifecycle data requires user_id and is read-only in Observatory."
    )
    lifecycle_fields = {
        field
        for section in lifecycle["render_schema"]["sections"]
        for field in section["fields"]
    }
    assert {
        "status",
        "requested_at",
        "completed_at",
        "stopped_at",
        "lifecycle_events",
        "failure_reasons",
        "verification_completed",
        "operator_recovery_completed",
    }.issubset(lifecycle_fields)

    storekit_matrix = panel_by_id["operator.storekit_matrix.apple_product_matrix"]
    assert storekit_matrix["supported_workload_ids"] == ["operator.storekit_matrix"]
    assert storekit_matrix["panel_type"] == "external_reference"
    assert storekit_matrix["data_source"]["kind"] == "route"
    assert storekit_matrix["data_source"]["method"] == "GET"
    assert storekit_matrix["data_source"]["route_template"] == (
        "/operator/storekit/apple-product-matrix"
    )
    assert storekit_matrix["data_source"]["required_params"] == []
    assert storekit_matrix["data_source"]["response_contract"] == (
        "apple_storekit_product_matrix_projection_v1"
    )
    assert storekit_matrix["evidence_route"] == (
        "/operator/storekit/apple-product-matrix"
    )
    storekit_fields = {
        field
        for section in storekit_matrix["render_schema"]["sections"]
        for field in section["fields"]
    }
    assert {
        "provider_environment",
        "matrix_complete",
        "queryable_product_ids",
        "product_types.status",
        "product_types.missing_product_keys",
        "product_types.mappings.provider_product_id",
    }.issubset(storekit_fields)
    assert all(panel["data_source"].get("method") in {None, "GET"} for panel in panels)

    serialized = str(payload).lower()
    assert "provider_token" not in serialized
    assert "raw_jws" not in serialized
    assert "signed_url" not in serialized


def test_operator_panel_descriptor_rejects_mutating_methods() -> None:
    with pytest.raises(ValidationError):
        OperatorPanelDataSource(
            kind="route",
            method="POST",
            route_template="/operator/users/{user_id}/deletion/dry-run",
        )


def test_operator_panel_descriptor_rejects_unsafe_markers() -> None:
    with pytest.raises(ValidationError):
        OperatorPanelDescriptor(
            panel_id="operator.unsafe",
            supported_workload_ids=["operator.account_deletion"],
            panel_type="evidence",
            label="Unsafe provider_token",
            display_order=10,
            required_modes=[],
            required_capabilities=[],
            visibility_policy="show",
            data_source=OperatorPanelDataSource(kind="workload_descriptor"),
            evidence_route="/operator/provider_token",
            render_schema={},
        )


def test_build_canonical_admin_view_aggregates_existing_outputs(monkeypatch) -> None:
    flow_id = "flow-admin-view"
    explanation = _explanation(flow_id)
    policy_result = AppReviewPolicyEngine().evaluate(explanation)
    report = PreFlightReport(
        flow_id=flow_id,
        scenario_id=None,
        explanation=explanation,
        counterfactual_result=None,
        policy_result=policy_result,
        policy_version_used="app_review_policy_v1",
        cache_hit=True,
        drift_risk_assessment=None,
        violations=[],
        reason_codes=[],
        recommendation="Ready for App Review pre-flight policy gate.",
    )

    class FakeExplanationEngine:
        def build_explanation(self, observed_flow_id: str):
            assert observed_flow_id == flow_id
            return explanation

    class FakePreFlightEngine:
        def run_preflight(self, *, flow_id=None, scenario=None):
            assert flow_id == "flow-admin-view"
            assert scenario is None
            return report

    class FakeAuditStore:
        def list_by_flow_id(self, observed_flow_id: str):
            assert observed_flow_id == flow_id
            return [{"audit_event_id": "app-review-audit-1"}]

    monkeypatch.setattr(
        decision_intelligence,
        "replay_flow",
        lambda observed_flow_id: {
            "flow_id": observed_flow_id,
            "event_count": 3,
            "ordered_events": [
                {
                    "timestamp": "2026-06-14T10:00:00+00:00",
                    "flow_id": observed_flow_id,
                    "source": "frontend",
                    "stage": "RECEIVED",
                    "event_type": "purchase_started",
                    "fields": {},
                },
                {
                    "timestamp": "2026-06-14T10:00:01+00:00",
                    "flow_id": observed_flow_id,
                    "source": "backend",
                    "stage": "VALIDATION_RESULT",
                    "event_type": "apple_iap_verify_stage",
                    "fields": {},
                },
                {
                    "timestamp": "2026-06-14T10:00:02+00:00",
                    "flow_id": observed_flow_id,
                    "source": "backend",
                    "stage": "SETTLEMENT_HANDOFF",
                    "event_type": "apple_iap_verify_stage",
                    "fields": {},
                },
            ],
            "grouped_by_stage": {
                "RECEIVED": [{}],
                "VALIDATION_RESULT": [{}],
                "SETTLEMENT_HANDOFF": [{}],
            },
            "reconstructed_timeline": {
                "entry_state": [],
                "routing_decision": [],
                "storekit_lifecycle": [{}],
                "apple_verify_stages": [{}],
                "settlement_handoff": [{}],
            },
        },
    )
    monkeypatch.setattr(
        explanation_module,
        "AppReviewExplanationEngine",
        FakeExplanationEngine,
    )
    monkeypatch.setattr(
        preflight_module,
        "AppReviewPreFlightEngine",
        FakePreFlightEngine,
    )
    monkeypatch.setattr(
        app_review_audit_store,
        "get_default_audit_event_store",
        lambda: FakeAuditStore(),
    )

    view = build_canonical_admin_view(flow_id).model_dump(mode="json")

    assert view["identity"] == {
        "flow_id": flow_id,
        "user_id": None,
        "environment": "sandbox",
    }
    assert (
        view["projection_references"]["flow_explanation_ref"]
        == (view["registry"]["flow_explanation_projection_ref"])
    )
    assert view["state_summary"] == {
        "lifecycle_state": "can_enter_app",
        "system_health_state": "PASS",
        "risk_state": "PASS",
    }
    assert view["aggregated_insights"]["routing_summary"]["final_route"] == "/home"
    assert view["aggregated_insights"]["payment_summary"]["settled"] is True
    assert view["policy_surface"]["policy_version_used"] == "app_review_policy_v1"
    assert view["policy_surface"]["policy_status"] == "PASS"
    assert view["policy_surface"]["evaluation_context_hash"] == (
        policy_result.evaluation_context_hash
    )
    assert view["policy_surface"]["evaluation_timestamp"] == (
        policy_result.evaluation_timestamp
    )
    assert view["policy_surface"]["reason_codes"] == []
    assert view["policy_surface"]["recommendation"] == (
        "Ready for App Review pre-flight policy gate."
    )
    assert view["policy_surface"]["cache_hit"] is True
    assert view["policy_surface"]["active_policy_version_id"] == "app_review_policy_v1"
    assert view["policy_surface"]["ruleset_hash"]
    assert view["policy_surface"]["description"] == (
        "Initial App Review pre-flight policy rules."
    )
    assert view["replay_surface"] == {
        "replay_event_count": 3,
        "replay_stage_count": 3,
        "replay_sources": ["frontend", "backend"],
        "ordered_stage_names": [
            "RECEIVED",
            "VALIDATION_RESULT",
            "SETTLEMENT_HANDOFF",
        ],
        "timeline_available": True,
        "missing_stage_reasons": [],
    }
    assert view["explanation_surface"]["routing_decision_chain"][0][
        "evaluated_conditions"
    ] == [
        {
            "condition": "can_enter_app",
            "result": True,
            "raw_jws": "[redacted]",
        }
    ]
    assert (
        view["explanation_surface"]["routing_decision_chain"][0]["input_state"]["email"]
        == "[redacted]"
    )
    assert view["explanation_surface"]["storekit_lifecycle_summary"] == {
        "product_id": "org.example.membership.monthly",
        "purchase_started": True,
        "purchase_completed": True,
        "verify_requested": True,
    }
    assert view["explanation_surface"]["settlement_outcome"] == {
        "settled": True,
        "membership_activated": True,
        "settlement_event_id": "settlement-1",
    }
    assert view["domain_surface"]["user_domain"]["resolved"] is False
    assert view["domain_surface"]["user_domain"]["unresolved_reason"] == (
        "flow replay does not expose user_id"
    )
    assert view["domain_surface"]["media_domain"]["resolved"] is False
    assert view["domain_surface"]["media_domain"]["unresolved_reason"] == (
        "flow replay does not expose media_id or lesson_id"
    )
    serialized = str(view)
    assert "raw-jws-token" not in serialized
    assert "raw-receipt-token" not in serialized
    assert "person@example.com" not in serialized
    assert view["observability_metadata"] == {
        "event_count": 1,
        "replay_available": True,
        "cache_hit_status": {
            "preflight": True,
            "policy": policy_result.cache_hit,
            "explanation": None,
        },
    }
    assert view["ui_hints"] == {
        "severity_level": "LOW",
        "recommended_view_mode": "timeline",
    }
