from __future__ import annotations

import asyncio
from typing import Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, model_validator

ReferenceKind = Literal["engine", "function", "mcp_tool", "repository", "route"]
OperatorWorkloadMode = Literal["inspect", "dry_run", "evidence", "audit", "execute"]
OperatorWorkloadRiskClass = Literal["low", "medium", "high", "critical"]
OperatorWorkloadStatus = Literal[
    "ready",
    "read_only",
    "dry_run_only",
    "backend_only",
    "service_only",
]
OperatorPanelCapability = Literal[
    "dry_run_supported",
    "execute_supported",
    "evidence_supported",
    "audit_supported",
]
OperatorPanelDataSourceKind = Literal[
    "none",
    "workload_descriptor",
    "projection_reference",
    "route",
    "external_reference",
]
OperatorPanelHttpMethod = Literal["GET"]
OperatorPanelType = Literal[
    "summary",
    "capability",
    "evidence",
    "lifecycle",
    "dry_run",
    "audit_log",
    "post_verification",
    "recovery",
    "external_reference",
]
OperatorPanelVisibilityPolicy = Literal[
    "show",
    "hide_when_unavailable",
    "disabled_when_unavailable",
    "disabled_reference_only",
]

_UNSAFE_OPERATOR_PANEL_MARKERS = (
    "provider_token",
    "raw_token",
    "access_token",
    "refresh_token",
    "id_token",
    "raw_jws",
    "signed_url",
    "storage_path",
    "bucket_path",
    "secret",
)


class CanonicalProjectionReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    projection_key: str
    owner: str
    reference_kind: ReferenceKind
    module_path: str
    symbol: str
    route_path: str | None = None
    lookup: dict[str, str | None] = Field(default_factory=dict)
    authority_note: str = "reference_only"
    unresolved_reason: str | None = None
    suggested_next_tool: str | None = None


class CanonicalObservabilityRegistry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "canonical_observability_registry_v1"
    authority_note: str = "reference_only_no_truth_computation"
    entry_state_projection_ref: CanonicalProjectionReference
    flow_explanation_projection_ref: CanonicalProjectionReference
    policy_preflight_projection_ref: CanonicalProjectionReference
    counterfactual_projection_ref: CanonicalProjectionReference
    user_domain_projection_ref: CanonicalProjectionReference
    media_projection_ref: CanonicalProjectionReference
    payment_projection_ref: CanonicalProjectionReference


class OperatorWorkloadDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workload_id: str
    operator_id: str
    label: str
    domain: str
    risk_class: OperatorWorkloadRiskClass
    status: OperatorWorkloadStatus
    supported_modes: list[OperatorWorkloadMode]
    authority_owner: str
    backing_route: str | None
    dry_run_supported: bool
    execute_supported: bool
    evidence_supported: bool
    audit_supported: bool
    ownership_reference: CanonicalProjectionReference


class OperatorPanelDataSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: OperatorPanelDataSourceKind
    method: OperatorPanelHttpMethod | None = None
    route_template: str | None = None
    required_params: list[str] = Field(default_factory=list)
    response_contract: str | None = None

    @model_validator(mode="after")
    def validate_route_source(self):
        if self.kind == "route" and self.method != "GET":
            raise ValueError("operator panel route data sources must use GET")
        if self.kind != "route" and self.method is not None:
            raise ValueError(
                "operator panel non-route data sources must not declare method"
            )
        return self


class OperatorPanelDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    panel_id: str
    supported_workload_ids: list[str]
    panel_type: OperatorPanelType
    label: str
    display_order: int
    required_modes: list[OperatorWorkloadMode] = Field(default_factory=list)
    required_capabilities: list[OperatorPanelCapability] = Field(default_factory=list)
    visibility_policy: OperatorPanelVisibilityPolicy = "show"
    data_source: OperatorPanelDataSource
    evidence_route: str | None = None
    render_schema: dict[str, Any] = Field(default_factory=dict)
    authority_note: str = "operator_panel_descriptor_only_no_execution"
    redaction_policy: str = "operator_safe_redacted"
    empty_state: str = "Panel data is not mounted."
    disabled_reason: str | None = None

    @model_validator(mode="after")
    def validate_safe_descriptor(self):
        inspected_values = [
            self.panel_id,
            self.label,
            self.evidence_route or "",
            str(self.data_source.model_dump(mode="json")),
            str(self.render_schema),
        ]
        normalized = " ".join(inspected_values).lower()
        normalized = normalized.replace("active_refresh_tokens", "active_session_count")
        for marker in _UNSAFE_OPERATOR_PANEL_MARKERS:
            if marker in normalized:
                raise ValueError(
                    f"operator panel descriptor exposes unsafe marker: {marker}"
                )
        return self


class OperatorPanelRegistry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "operator_panel_registry_v1"
    authority_note: str = "panel_registry_only_no_execution"
    panels: list[OperatorPanelDescriptor]

    @model_validator(mode="after")
    def validate_unique_panel_ids(self):
        panel_ids = [panel.panel_id for panel in self.panels]
        if len(panel_ids) != len(set(panel_ids)):
            raise ValueError("operator panel ids must be unique")
        return self


class OperatorWorkloadRegistry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "operator_workload_registry_v1"
    authority_note: str = "workload_registry_only_no_execution"
    observatory_runtime_note: str = "extends_existing_canonical_observability_registry"
    mutation_authority_note: str = (
        "execution_remains_owned_by_operator_routes_admin_ops_and_domain_services"
    )
    workloads: list[OperatorWorkloadDescriptor]
    panel_registry: OperatorPanelRegistry

    @model_validator(mode="after")
    def validate_panel_workload_references(self):
        workload_ids = {workload.workload_id for workload in self.workloads}
        for panel in self.panel_registry.panels:
            unknown_ids = set(panel.supported_workload_ids) - workload_ids
            if unknown_ids:
                raise ValueError(
                    "operator panel references unknown workload ids: "
                    + ", ".join(sorted(unknown_ids))
                )
        return self


class CanonicalAdminIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    flow_id: str
    user_id: str | None = None
    environment: str | None = None


class CanonicalAdminStateSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lifecycle_state: str | None = None
    system_health_state: str | None = None
    risk_state: str | None = None


class CanonicalProjectionReferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry_state_ref: CanonicalProjectionReference
    flow_explanation_ref: CanonicalProjectionReference
    policy_preflight_ref: CanonicalProjectionReference
    counterfactual_ref: CanonicalProjectionReference
    user_domain_ref: CanonicalProjectionReference
    media_ref: CanonicalProjectionReference
    payment_ref: CanonicalProjectionReference


class CanonicalAdminAggregatedInsights(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_failure_domain: str | None = None
    routing_summary: dict[str, Any]
    apple_verification_summary: dict[str, Any]
    payment_summary: dict[str, Any]


class CanonicalAdminPolicySurface(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_version_used: str | None = None
    active_policy_version_id: str | None = None
    ruleset_hash: str | None = None
    description: str | None = None
    evaluation_context_hash: str | None = None
    evaluation_timestamp: str | None = None
    policy_status: str | None = None
    violations: list[dict[str, Any]] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)
    recommendation: str | None = None
    cache_hit: bool | None = None
    drift_risk_assessment: dict[str, Any] | None = None


class CanonicalAdminReplaySurface(BaseModel):
    model_config = ConfigDict(extra="forbid")

    replay_event_count: int
    replay_stage_count: int
    replay_sources: list[str] = Field(default_factory=list)
    ordered_stage_names: list[str] = Field(default_factory=list)
    timeline_available: bool
    missing_stage_reasons: list[str] = Field(default_factory=list)


class CanonicalAdminExplanationSurface(BaseModel):
    model_config = ConfigDict(extra="forbid")

    routing_decision_chain: list[dict[str, Any]] = Field(default_factory=list)
    storekit_lifecycle_summary: dict[str, Any] = Field(default_factory=dict)
    apple_stage_timeline: list[dict[str, Any]] = Field(default_factory=list)
    settlement_outcome: dict[str, Any] = Field(default_factory=dict)


class CanonicalAdminUserDomainSurface(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolved: bool
    unresolved_reason: str | None = None
    suggested_next_tool: str | None = None
    status: str | None = None
    auth_state_summary: dict[str, Any] = Field(default_factory=dict)
    onboarding_state: str | None = None
    profile_present: bool | None = None
    membership_truth_source: str | None = None
    course_truth_available: bool | None = None
    inconsistencies: list[dict[str, Any]] = Field(default_factory=list)


class CanonicalAdminMediaDomainSurface(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolved: bool
    unresolved_reason: str | None = None
    suggested_next_tool: str | None = None
    status: str | None = None
    safe_media_health_summary: dict[str, Any] = Field(default_factory=dict)
    runtime_projection_status: str | None = None
    worker_media_issue_count: int | None = None
    inconsistencies: list[dict[str, Any]] = Field(default_factory=list)


class CanonicalAdminDomainSurface(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_domain: CanonicalAdminUserDomainSurface
    media_domain: CanonicalAdminMediaDomainSurface


class CanonicalAdminObservabilityMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_count: int
    replay_available: bool
    cache_hit_status: dict[str, bool | None]


class CanonicalAdminDriftContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_drift_state: dict[str, Any] | None = None
    explanation_drift_state: dict[str, Any] | None = None


class CanonicalAdminUiHints(BaseModel):
    model_config = ConfigDict(extra="forbid")

    severity_level: str
    recommended_view_mode: str


class CanonicalAdminView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "canonical_admin_view_v1"
    authority_note: str = "observability_projection_not_domain_truth"
    identity: CanonicalAdminIdentity
    registry: CanonicalObservabilityRegistry
    state_summary: CanonicalAdminStateSummary
    projection_references: CanonicalProjectionReferences
    aggregated_insights: CanonicalAdminAggregatedInsights
    policy_surface: CanonicalAdminPolicySurface
    replay_surface: CanonicalAdminReplaySurface
    explanation_surface: CanonicalAdminExplanationSurface
    domain_surface: CanonicalAdminDomainSurface
    observability_metadata: CanonicalAdminObservabilityMetadata
    drift_context: CanonicalAdminDriftContext
    ui_hints: CanonicalAdminUiHints


class ProjectionMappingLayer:
    def resolve(
        self,
        flow_id: str,
        *,
        user_id: str | None = None,
        media_id: str | None = None,
        lesson_id: str | None = None,
    ) -> CanonicalObservabilityRegistry:
        normalized_flow_id = normalize_flow_id(flow_id)
        return CanonicalObservabilityRegistry(
            entry_state_projection_ref=_reference(
                projection_key="entry_state",
                owner="entry_state_system",
                reference_kind="route",
                module_path="backend.app.routes.entry_state",
                symbol="build_entry_state",
                route_path="/entry-state",
                lookup={"flow_id": normalized_flow_id, "user_id": user_id},
                unresolved_reason=(
                    None
                    if user_id
                    else "entry_state requires an authenticated CurrentUser"
                ),
                suggested_next_tool="GET /entry-state as the authenticated user",
            ),
            flow_explanation_projection_ref=_reference(
                projection_key="flow_explanation",
                owner="app_review_explanation",
                reference_kind="engine",
                module_path="backend.app.services.app_review_explanation",
                symbol="AppReviewExplanationEngine.build_explanation",
                route_path=f"/flow/{normalized_flow_id}/explain",
                lookup={"flow_id": normalized_flow_id},
                suggested_next_tool=f"GET /flow/{normalized_flow_id}/explain",
            ),
            policy_preflight_projection_ref=_reference(
                projection_key="policy_preflight",
                owner="app_review_preflight",
                reference_kind="engine",
                module_path="backend.app.services.app_review_preflight",
                symbol="AppReviewPreFlightEngine.run_preflight",
                route_path=f"/flow/{normalized_flow_id}/preflight",
                lookup={"flow_id": normalized_flow_id},
                suggested_next_tool=f"GET /flow/{normalized_flow_id}/preflight",
            ),
            counterfactual_projection_ref=_reference(
                projection_key="counterfactual",
                owner="counterfactual_execution",
                reference_kind="engine",
                module_path="backend.app.services.counterfactual_execution",
                symbol="CounterfactualExecutionEngine.run_counterfactual",
                route_path=f"/flow/{normalized_flow_id}/preflight-simulate",
                lookup={"baseline_flow_id": normalized_flow_id},
                unresolved_reason="requires an explicit CounterfactualScenario",
                suggested_next_tool=(
                    f"POST /flow/{normalized_flow_id}/preflight-simulate"
                ),
            ),
            user_domain_projection_ref=_reference(
                projection_key="user_domain",
                owner="domain_observability",
                reference_kind="mcp_tool",
                module_path="backend.app.services.domain_observability",
                symbol="inspect_user",
                route_path="/mcp/domain-observability",
                lookup={"flow_id": normalized_flow_id, "user_id": user_id},
                unresolved_reason=(
                    None if user_id else "flow replay does not expose user_id"
                ),
                suggested_next_tool="MCP domain_observability.inspect_user",
            ),
            media_projection_ref=_reference(
                projection_key="media",
                owner="media_control_plane_observability",
                reference_kind="mcp_tool",
                module_path="backend.app.services.media_control_plane_observability",
                symbol="validate_runtime_projection",
                route_path="/mcp/media-control-plane",
                lookup={
                    "flow_id": normalized_flow_id,
                    "media_id": media_id,
                    "lesson_id": lesson_id,
                },
                unresolved_reason=(
                    None
                    if media_id or lesson_id
                    else "flow replay does not expose media_id or lesson_id"
                ),
                suggested_next_tool=(
                    "MCP media_control_plane.validate_runtime_projection"
                ),
            ),
            payment_projection_ref=_reference(
                projection_key="payment",
                owner="payment_settlement",
                reference_kind="repository",
                module_path="backend.app.repositories.purchase_settlement_events",
                symbol="replay_result_for_record",
                route_path=None,
                lookup={"flow_id": normalized_flow_id},
                suggested_next_tool=(
                    "purchase_settlement_events.replay_result_for_record"
                ),
            ),
        )


def build_operator_workload_registry() -> OperatorWorkloadRegistry:
    workloads = [
        OperatorWorkloadDescriptor(
            workload_id="operator.account_deletion",
            operator_id="account_deletion",
            label="Account Deletion",
            domain="identity_lifecycle",
            risk_class="critical",
            status="ready",
            supported_modes=[
                "inspect",
                "dry_run",
                "evidence",
                "audit",
                "execute",
            ],
            authority_owner="account_deletion_service",
            backing_route="/operator/users/{user_id}/deletion/lifecycle",
            dry_run_supported=True,
            execute_supported=True,
            evidence_supported=True,
            audit_supported=True,
            ownership_reference=_reference(
                projection_key="operator.account_deletion",
                owner="account_deletion_service",
                reference_kind="route",
                module_path="backend.app.routes.operator",
                symbol="operator_user_deletion_lifecycle",
                route_path="/operator/users/{user_id}/deletion/lifecycle",
                lookup={"user_id": None, "request_id": None},
                suggested_next_tool=(
                    "GET /operator/users/{user_id}/deletion/lifecycle"
                ),
            ),
        ),
        OperatorWorkloadDescriptor(
            workload_id="operator.invitation_membership_retirement",
            operator_id="invitation_membership_retirement",
            label="Invitation Membership Retirement",
            domain="membership_repair",
            risk_class="high",
            status="backend_only",
            supported_modes=["dry_run", "evidence", "audit", "execute"],
            authority_owner="operator_membership_repair_service",
            backing_route=None,
            dry_run_supported=True,
            execute_supported=True,
            evidence_supported=True,
            audit_supported=True,
            ownership_reference=_reference(
                projection_key="operator.invitation_membership_retirement",
                owner="operator_membership_repair_service",
                reference_kind="function",
                module_path=("backend.app.services.operator_membership_repair_service"),
                symbol="retire_active_invitation_membership",
                route_path=None,
                lookup={"user_id": None, "membership_id": None},
                unresolved_reason="operator workflow is implemented by the membership repair service",
                suggested_next_tool=(
                    "backend/app/services/operator_membership_repair_service.py"
                ),
            ),
        ),
        OperatorWorkloadDescriptor(
            workload_id="operator.invitation_deliverability",
            operator_id="invitation_deliverability",
            label="Invitation Deliverability",
            domain="invitation_repair",
            risk_class="high",
            status="read_only",
            supported_modes=["inspect", "dry_run", "evidence", "audit"],
            authority_owner="operator_invitation_deliverability_service",
            backing_route="/operator/invitations/{invitation_id}/deliverability/evidence",
            dry_run_supported=True,
            execute_supported=False,
            evidence_supported=True,
            audit_supported=True,
            ownership_reference=_reference(
                projection_key="operator.invitation_deliverability",
                owner="operator_invitation_deliverability_service",
                reference_kind="route",
                module_path="backend.app.routes.operator",
                symbol="invitation_deliverability_evidence",
                route_path="/operator/invitations/{invitation_id}/deliverability/evidence",
                lookup={"invitation_id": None},
                suggested_next_tool=(
                    "GET /operator/invitations/{invitation_id}/deliverability/evidence"
                ),
            ),
        ),
        OperatorWorkloadDescriptor(
            workload_id="operator.storekit_matrix",
            operator_id="storekit_matrix",
            label="StoreKit Matrix",
            domain="commerce_storekit",
            risk_class="medium",
            status="read_only",
            supported_modes=["evidence"],
            authority_owner="storekit_product_matrix",
            backing_route="/operator/storekit/apple-product-matrix",
            dry_run_supported=False,
            execute_supported=False,
            evidence_supported=True,
            audit_supported=False,
            ownership_reference=_reference(
                projection_key="operator.storekit_matrix",
                owner="storekit_product_matrix",
                reference_kind="route",
                module_path="backend.app.routes.operator",
                symbol="apple_product_matrix",
                route_path="/operator/storekit/apple-product-matrix",
                lookup={},
                suggested_next_tool="GET /operator/storekit/apple-product-matrix",
            ),
        ),
        OperatorWorkloadDescriptor(
            workload_id="operator.storekit_mapping_planner",
            operator_id="storekit_mapping_planner",
            label="StoreKit Mapping Planner",
            domain="commerce_storekit",
            risk_class="high",
            status="service_only",
            supported_modes=["dry_run", "evidence"],
            authority_owner="apple_storekit_mapping_planner",
            backing_route=None,
            dry_run_supported=True,
            execute_supported=False,
            evidence_supported=True,
            audit_supported=False,
            ownership_reference=_reference(
                projection_key="operator.storekit_mapping_planner",
                owner="apple_storekit_mapping_planner",
                reference_kind="function",
                module_path="backend.app.services.apple_storekit_mapping_planner",
                symbol="build_apple_storekit_mapping_plan",
                route_path=None,
                lookup={},
                unresolved_reason="planner is service backed in Phase 1",
                suggested_next_tool=(
                    "backend.app.services.apple_storekit_mapping_planner"
                ),
            ),
        ),
        OperatorWorkloadDescriptor(
            workload_id="operator.canonical_family_offer.commerce_inventory",
            operator_id="canonical_family_offer_commerce_inventory",
            label="Canonical Family Offer Commerce Inventory",
            domain="commerce_family_offer",
            risk_class="medium",
            status="read_only",
            supported_modes=["inspect", "evidence"],
            authority_owner="operator_canonical_family_offer_inventory_service",
            backing_route="/operator/commerce/family-offers/inventory",
            dry_run_supported=False,
            execute_supported=False,
            evidence_supported=True,
            audit_supported=False,
            ownership_reference=_reference(
                projection_key="operator.canonical_family_offer.commerce_inventory",
                owner="operator_canonical_family_offer_inventory_service",
                reference_kind="route",
                module_path="backend.app.routes.operator",
                symbol="canonical_family_offer_commerce_inventory",
                route_path="/operator/commerce/family-offers/inventory",
                lookup={},
                suggested_next_tool=(
                    "GET /operator/commerce/family-offers/inventory"
                ),
            ),
        ),
        OperatorWorkloadDescriptor(
            workload_id="operator.canonical_family_offer.ratification",
            operator_id="canonical_family_offer_ratification",
            label="Canonical Offer Ratification",
            domain="commerce_family_offer",
            risk_class="medium",
            status="read_only",
            supported_modes=["inspect", "evidence"],
            authority_owner="operator_canonical_family_offer_ratification_service",
            backing_route="/operator/commerce/family-offers/ratification",
            dry_run_supported=False,
            execute_supported=False,
            evidence_supported=True,
            audit_supported=False,
            ownership_reference=_reference(
                projection_key="operator.canonical_family_offer.ratification",
                owner="operator_canonical_family_offer_ratification_service",
                reference_kind="route",
                module_path="backend.app.routes.operator",
                symbol="canonical_family_offer_ratification",
                route_path="/operator/commerce/family-offers/ratification",
                lookup={},
                suggested_next_tool=(
                    "GET /operator/commerce/family-offers/ratification"
                ),
            ),
        ),
        OperatorWorkloadDescriptor(
            workload_id="operator.canonical_family_offer.preparation_plan",
            operator_id="canonical_family_offer_preparation_plan",
            label="Canonical Family Offer Preparation Plan",
            domain="commerce_family_offer",
            risk_class="high",
            status="ready",
            supported_modes=["dry_run", "evidence", "audit", "execute"],
            authority_owner="operator_canonical_family_offer_preparation_plan_service",
            backing_route="/operator/commerce/family-offers/preparation-plan",
            dry_run_supported=True,
            execute_supported=True,
            evidence_supported=True,
            audit_supported=True,
            ownership_reference=_reference(
                projection_key="operator.canonical_family_offer.preparation_plan",
                owner="operator_canonical_family_offer_preparation_plan_service",
                reference_kind="route",
                module_path="backend.app.routes.operator",
                symbol="canonical_family_offer_preparation_plan",
                route_path="/operator/commerce/family-offers/preparation-plan",
                lookup={},
                suggested_next_tool=(
                    "GET /operator/commerce/family-offers/preparation-plan; "
                    "POST /operator/commerce/family-offers/"
                    "preparation-plan/execute for digest-bound CREATE_BINDING or "
                    "CREATE_STRIPE_PRODUCT actions"
                ),
            ),
        ),
        OperatorWorkloadDescriptor(
            workload_id="operator.commerce_repair",
            operator_id="commerce_repair",
            label="Commerce Repair",
            domain="commerce_repair",
            risk_class="critical",
            status="service_only",
            supported_modes=["dry_run", "evidence", "audit"],
            authority_owner="onboarding_checkout_recovery_services",
            backing_route=None,
            dry_run_supported=True,
            execute_supported=False,
            evidence_supported=True,
            audit_supported=True,
            ownership_reference=_reference(
                projection_key="operator.commerce_repair",
                owner="onboarding_checkout_recovery_services",
                reference_kind="function",
                module_path=(
                    "backend.app.services.onboarding_checkout_attempt_backfill"
                ),
                symbol="build_onboarding_checkout_attempt_backfill_report",
                route_path=None,
                lookup={"user_id": None, "email": None},
                unresolved_reason="repair services have no Phase 1 HTTP adapter",
                suggested_next_tool=(
                    "backend.app.services.onboarding_checkout_attempt_backfill"
                ),
            ),
        ),
    ]
    return OperatorWorkloadRegistry(
        workloads=workloads,
        panel_registry=build_operator_panel_registry(workloads),
    )


def build_operator_panel_registry(
    workloads: list[OperatorWorkloadDescriptor],
) -> OperatorPanelRegistry:
    workload_ids = [workload.workload_id for workload in workloads]
    return OperatorPanelRegistry(
        panels=[
            OperatorPanelDescriptor(
                panel_id="operator.summary",
                supported_workload_ids=workload_ids,
                panel_type="summary",
                label="Summary",
                display_order=10,
                required_modes=[],
                required_capabilities=[],
                visibility_policy="show",
                data_source=OperatorPanelDataSource(kind="workload_descriptor"),
                evidence_route=None,
                render_schema={
                    "fields": [
                        "workload_id",
                        "operator_id",
                        "label",
                        "domain",
                        "risk_class",
                        "status",
                        "authority_owner",
                        "backing_route",
                    ]
                },
                empty_state="Workload descriptor is not mounted.",
            ),
            OperatorPanelDescriptor(
                panel_id="operator.capability",
                supported_workload_ids=workload_ids,
                panel_type="capability",
                label="Capability",
                display_order=20,
                required_modes=[],
                required_capabilities=[],
                visibility_policy="show",
                data_source=OperatorPanelDataSource(kind="workload_descriptor"),
                evidence_route=None,
                render_schema={
                    "fields": [
                        "supported_modes",
                        "dry_run_supported",
                        "execute_supported",
                        "evidence_supported",
                        "audit_supported",
                    ]
                },
                empty_state="Capability metadata is not mounted.",
            ),
            OperatorPanelDescriptor(
                panel_id="operator.evidence",
                supported_workload_ids=workload_ids,
                panel_type="evidence",
                label="Evidence",
                display_order=30,
                required_modes=["evidence"],
                required_capabilities=["evidence_supported"],
                visibility_policy="disabled_when_unavailable",
                data_source=OperatorPanelDataSource(kind="projection_reference"),
                evidence_route=None,
                render_schema={
                    "reference": "ownership_reference",
                    "fields": [
                        "projection_key",
                        "owner",
                        "reference_kind",
                        "module_path",
                        "symbol",
                        "route_path",
                        "lookup",
                        "authority_note",
                        "unresolved_reason",
                        "suggested_next_tool",
                    ],
                },
                empty_state="Evidence reference is not mounted.",
            ),
            OperatorPanelDescriptor(
                panel_id="operator.invitation_membership_retirement.evidence",
                supported_workload_ids=["operator.invitation_membership_retirement"],
                panel_type="evidence",
                label="Membership Evidence",
                display_order=40,
                required_modes=["evidence"],
                required_capabilities=["evidence_supported"],
                visibility_policy="disabled_when_unavailable",
                data_source=OperatorPanelDataSource(
                    kind="route",
                    method="GET",
                    route_template=(
                        "/operator/users/{user_id}/invitation-memberships/"
                        "{membership_id}/retirement/evidence"
                    ),
                    required_params=["user_id", "membership_id"],
                    response_contract=(
                        "invitation_membership_retirement_evidence_projection_v1"
                    ),
                ),
                evidence_route=(
                    "/operator/users/{user_id}/invitation-memberships/"
                    "{membership_id}/retirement/evidence"
                ),
                render_schema={
                    "sections": [
                        {
                            "label": "Identity",
                            "fields": [
                                "schema_version",
                                "user_id",
                                "membership_id",
                                "authority_note",
                            ],
                        },
                        {
                            "label": "Membership",
                            "fields": [
                                "source",
                                "status",
                                "effective_at",
                                "expires_at",
                                "canceled_at",
                                "ended_at",
                                "provider",
                                "has_provider_customer_id",
                                "has_provider_subscription_id",
                            ],
                        },
                        {
                            "label": "Dry-run classification",
                            "fields": [
                                "dry_run_classification",
                                "mutated",
                                "would_mutate",
                                "no_op",
                                "previous_status",
                                "resulting_status",
                            ],
                        },
                        {
                            "label": "Proposed mutation",
                            "fields": [
                                "proposed_mutation.status",
                                "proposed_mutation.expires_at",
                                "proposed_mutation.canceled_at",
                                "proposed_mutation.ended_at",
                                "proposed_mutation.audit_step",
                            ],
                        },
                        {
                            "label": "Refusal",
                            "fields": [
                                "refusal_code",
                                "refusal_message",
                            ],
                        },
                    ]
                },
                empty_state=(
                    "Select user_id and membership_id to mount invitation "
                    "membership retirement evidence."
                ),
                disabled_reason=(
                    "Invitation membership retirement evidence requires user_id "
                    "and membership_id and is read-only in Observatory."
                ),
            ),
            OperatorPanelDescriptor(
                panel_id="operator.invitation_membership_retirement.audit_log",
                supported_workload_ids=["operator.invitation_membership_retirement"],
                panel_type="audit_log",
                label="Audit Log",
                display_order=50,
                required_modes=["audit"],
                required_capabilities=["audit_supported"],
                visibility_policy="disabled_when_unavailable",
                data_source=OperatorPanelDataSource(
                    kind="route",
                    method="GET",
                    route_template=(
                        "/operator/users/{user_id}/invitation-memberships/"
                        "{membership_id}/retirement/audit-log"
                    ),
                    required_params=["user_id", "membership_id"],
                    response_contract=(
                        "invitation_membership_retirement_audit_projection_v1"
                    ),
                ),
                evidence_route=(
                    "/operator/users/{user_id}/invitation-memberships/"
                    "{membership_id}/retirement/audit-log"
                ),
                render_schema={
                    "sections": [
                        {
                            "label": "Audit source",
                            "fields": [
                                "schema_version",
                                "user_id",
                                "membership_id",
                                "audit_step",
                                "authority_note",
                            ],
                        },
                        {
                            "label": "Billing logs",
                            "fields": [
                                "billing_logs.timestamp",
                                "billing_logs.repair_reason",
                                "billing_logs.previous_status",
                                "billing_logs.new_status",
                                "billing_logs.operator_path",
                            ],
                        },
                    ]
                },
                empty_state=(
                    "No invitation membership retirement audit entries are "
                    "mounted for this user_id and membership_id."
                ),
                disabled_reason=(
                    "Invitation membership retirement audit requires user_id "
                    "and membership_id and is read-only in Observatory."
                ),
            ),
            OperatorPanelDescriptor(
                panel_id="operator.invitation_deliverability.evidence",
                supported_workload_ids=["operator.invitation_deliverability"],
                panel_type="evidence",
                label="Deliverability Evidence",
                display_order=40,
                required_modes=["evidence"],
                required_capabilities=["evidence_supported"],
                visibility_policy="disabled_when_unavailable",
                data_source=OperatorPanelDataSource(
                    kind="route",
                    method="GET",
                    route_template=(
                        "/operator/invitations/{invitation_id}/deliverability/evidence"
                    ),
                    required_params=["invitation_id"],
                    response_contract="invitation_deliverability_evidence_projection_v1",
                ),
                evidence_route=(
                    "/operator/invitations/{invitation_id}/deliverability/evidence"
                ),
                render_schema={
                    "sections": [
                        {
                            "label": "Invitation",
                            "fields": [
                                "schema_version",
                                "invitation_id",
                                "recipient_email",
                                "teacher_id",
                                "authority_note",
                            ],
                        },
                        {
                            "label": "Deliverability state",
                            "fields": [
                                "status",
                                "delivery_state",
                                "delivery_state_reason",
                                "redeemed",
                                "redeemed_at",
                                "expires_at",
                            ],
                        },
                        {
                            "label": "Grants",
                            "fields": [
                                "membership_grant_summary.enabled",
                                "membership_grant_summary.duration_unit",
                                "membership_grant_summary.duration_value",
                                "course_grant_summary.count",
                                "course_grant_summary.course_ids",
                            ],
                        },
                        {
                            "label": "Dry-run classification",
                            "fields": [
                                "dry_run_classification",
                                "mutated",
                                "would_mutate",
                                "no_op",
                                "previous_status",
                                "resulting_status",
                                "previous_delivery_state",
                                "resulting_delivery_state",
                            ],
                        },
                        {
                            "label": "Proposed mutation",
                            "fields": [
                                "proposed_mutation.delivery_state",
                                "proposed_mutation.delivery_state_reason",
                                "proposed_mutation.event_type",
                            ],
                        },
                        {
                            "label": "Refusal",
                            "fields": [
                                "refusal_code",
                                "refusal_message",
                            ],
                        },
                    ]
                },
                empty_state=(
                    "Select invitation_id to mount invitation deliverability evidence."
                ),
                disabled_reason=(
                    "Invitation deliverability evidence requires invitation_id "
                    "and is read-only in Observatory."
                ),
            ),
            OperatorPanelDescriptor(
                panel_id="operator.invitation_deliverability.audit_log",
                supported_workload_ids=["operator.invitation_deliverability"],
                panel_type="audit_log",
                label="Audit Log",
                display_order=50,
                required_modes=["audit"],
                required_capabilities=["audit_supported"],
                visibility_policy="disabled_when_unavailable",
                data_source=OperatorPanelDataSource(
                    kind="route",
                    method="GET",
                    route_template=(
                        "/operator/invitations/{invitation_id}/deliverability/audit-log"
                    ),
                    required_params=["invitation_id"],
                    response_contract="invitation_deliverability_audit_projection_v1",
                ),
                evidence_route=(
                    "/operator/invitations/{invitation_id}/deliverability/audit-log"
                ),
                render_schema={
                    "sections": [
                        {
                            "label": "Audit source",
                            "fields": [
                                "schema_version",
                                "invitation_id",
                                "audit_event_type",
                                "authority_note",
                            ],
                        },
                        {
                            "label": "Lifecycle events",
                            "fields": [
                                "lifecycle_events.timestamp",
                                "lifecycle_events.event_type",
                                "lifecycle_events.previous_delivery_state",
                                "lifecycle_events.new_delivery_state",
                                "lifecycle_events.repair_reason",
                                "lifecycle_events.operator_path",
                            ],
                        },
                    ]
                },
                empty_state=(
                    "No invitation deliverability lifecycle events are mounted "
                    "for this invitation_id."
                ),
                disabled_reason=(
                    "Invitation deliverability audit requires invitation_id "
                    "and is read-only in Observatory."
                ),
            ),
            OperatorPanelDescriptor(
                panel_id="operator.account_deletion.lifecycle",
                supported_workload_ids=["operator.account_deletion"],
                panel_type="lifecycle",
                label="Lifecycle",
                display_order=40,
                required_modes=["evidence"],
                required_capabilities=["evidence_supported"],
                visibility_policy="disabled_when_unavailable",
                data_source=OperatorPanelDataSource(
                    kind="route",
                    method="GET",
                    route_template="/operator/users/{user_id}/deletion/lifecycle",
                    required_params=["user_id"],
                    response_contract="account_deletion_lifecycle_projection_v1",
                ),
                evidence_route="/operator/users/{user_id}/deletion/lifecycle",
                render_schema={
                    "sections": [
                        {
                            "label": "Identity",
                            "fields": [
                                "request_id",
                                "subject_user_id",
                                "requested_by_user_id",
                            ],
                        },
                        {
                            "label": "Lifecycle state",
                            "fields": [
                                "status",
                                "request_status",
                                "request_status_drift",
                                "subject_state",
                                "clear_auth",
                                "route",
                            ],
                        },
                        {
                            "label": "Timeline",
                            "fields": [
                                "requested_at",
                                "first_event_at",
                                "last_event_at",
                                "completed_at",
                                "stopped_at",
                                "event_count",
                                "lifecycle_events",
                            ],
                        },
                        {
                            "label": "Recovery",
                            "fields": [
                                "failure_reasons",
                                "operator_recovery_completed",
                            ],
                        },
                        {
                            "label": "Post verification",
                            "fields": [
                                "verification_completed",
                                "execution_completed",
                                "provider_auth_disabled",
                                "provider_auth_verified",
                                "active_refresh_tokens",
                                "active_user_devices",
                                "pending_notification_deliveries",
                                "pending_push_device_deliveries",
                            ],
                        },
                    ]
                },
                empty_state="Select a user_id to mount the account deletion lifecycle projection.",
                disabled_reason="Lifecycle data requires user_id and is read-only in Observatory.",
            ),
            OperatorPanelDescriptor(
                panel_id="operator.storekit_matrix.apple_product_matrix",
                supported_workload_ids=["operator.storekit_matrix"],
                panel_type="external_reference",
                label="Apple Product Matrix",
                display_order=40,
                required_modes=["evidence"],
                required_capabilities=["evidence_supported"],
                visibility_policy="disabled_when_unavailable",
                data_source=OperatorPanelDataSource(
                    kind="route",
                    method="GET",
                    route_template="/operator/storekit/apple-product-matrix",
                    required_params=[],
                    response_contract="apple_storekit_product_matrix_projection_v1",
                ),
                evidence_route="/operator/storekit/apple-product-matrix",
                render_schema={
                    "sections": [
                        {
                            "label": "Matrix health",
                            "fields": [
                                "provider",
                                "platform",
                                "provider_environment",
                                "matrix_complete",
                            ],
                        },
                        {
                            "label": "Products discovered",
                            "fields": [
                                "queryable_product_ids",
                                "product_types.product_type",
                                "product_types.queryable_product_ids",
                            ],
                        },
                        {
                            "label": "Products missing",
                            "fields": [
                                "product_types.missing_product_keys",
                                "product_types.unavailable_reason",
                            ],
                        },
                        {
                            "label": "Mapping status",
                            "fields": [
                                "product_types.status",
                                "product_types.mappings.product_key",
                                "product_types.mappings.provider_product_id",
                                "product_types.mappings.store_product_type",
                                "product_types.mappings.amount_cents",
                                "product_types.mappings.currency",
                            ],
                        },
                    ]
                },
                empty_state="StoreKit product matrix payload is not mounted.",
                disabled_reason="StoreKit Matrix data is read-only in Observatory.",
            ),
            OperatorPanelDescriptor(
                panel_id="operator.canonical_family_offer.commerce_inventory",
                supported_workload_ids=[
                    "operator.canonical_family_offer.commerce_inventory"
                ],
                panel_type="evidence",
                label="Commerce Inventory",
                display_order=40,
                required_modes=["evidence"],
                required_capabilities=["evidence_supported"],
                visibility_policy="disabled_when_unavailable",
                data_source=OperatorPanelDataSource(
                    kind="route",
                    method="GET",
                    route_template="/operator/commerce/family-offers/inventory",
                    required_params=[],
                    response_contract=(
                        "canonical_family_offer_commerce_inventory_projection_v1"
                    ),
                ),
                evidence_route="/operator/commerce/family-offers/inventory",
                render_schema={
                    "sections": [
                        {
                            "label": "Inventory summary",
                            "fields": [
                                "schema_version",
                                "generated_at",
                                "environment",
                                "total_family_count",
                                "eligible_family_count",
                                "ready_family_count",
                            ],
                        },
                        {
                            "label": "Family rows",
                            "fields": [
                                "family_rows.course_group_id",
                                "family_rows.family_name",
                                "family_rows.teacher_id",
                                "family_rows.eligible_for_family_offer",
                                "family_rows.inventory_status",
                                "family_rows.intro_courses",
                                "family_rows.premium_purchase_courses",
                                "family_rows.existing_special_offers",
                                "family_rows.package_course_ids",
                                "family_rows.readiness_summary",
                                "family_rows.stripe_summary",
                                "family_rows.binding_summary",
                            ],
                        },
                    ]
                },
                empty_state="Canonical Family Offer commerce inventory is not mounted.",
                disabled_reason=(
                    "Commerce Inventory is read-only in Observatory."
                ),
            ),
            OperatorPanelDescriptor(
                panel_id="operator.canonical_family_offer.ratification.candidate_comparison",
                supported_workload_ids=[
                    "operator.canonical_family_offer.ratification"
                ],
                panel_type="evidence",
                label="Candidate Comparison",
                display_order=40,
                required_modes=["evidence"],
                required_capabilities=["evidence_supported"],
                visibility_policy="disabled_when_unavailable",
                data_source=OperatorPanelDataSource(
                    kind="route",
                    method="GET",
                    route_template="/operator/commerce/family-offers/ratification",
                    required_params=[],
                    response_contract=(
                        "canonical_family_offer_ratification_projection_v1"
                    ),
                ),
                evidence_route="/operator/commerce/family-offers/ratification",
                render_schema={
                    "sections": [
                        {
                            "label": "Candidate policy",
                            "fields": [
                                "schema_version",
                                "generated_at",
                                "environment",
                                "policy.discount_percent",
                                "policy.openai_hero_image_required",
                                "policy.openai_product_description_required",
                            ],
                        },
                        {
                            "label": "Candidates",
                            "fields": [
                                "family_rows.family_name",
                                "family_rows.existing_candidates.special_offer_id",
                                "family_rows.existing_candidates.title",
                                "family_rows.existing_candidates.lifecycle_status",
                                "family_rows.existing_candidates.sellable",
                                "family_rows.existing_candidates.price_amount_cents",
                                "family_rows.existing_candidates.price_currency",
                                "family_rows.existing_candidates.package_course_ids",
                                "family_rows.existing_candidates.package_course_titles",
                                "family_rows.existing_candidates.strengths",
                                "family_rows.existing_candidates.blockers",
                            ],
                        },
                    ]
                },
                empty_state="Canonical Family Offer candidates are not mounted.",
                disabled_reason=(
                    "Canonical Offer Ratification is read-only in Observatory."
                ),
            ),
            OperatorPanelDescriptor(
                panel_id="operator.canonical_family_offer.ratification.canonical_recommendation",
                supported_workload_ids=[
                    "operator.canonical_family_offer.ratification"
                ],
                panel_type="evidence",
                label="Canonical Recommendation",
                display_order=50,
                required_modes=["evidence"],
                required_capabilities=["evidence_supported"],
                visibility_policy="disabled_when_unavailable",
                data_source=OperatorPanelDataSource(
                    kind="route",
                    method="GET",
                    route_template="/operator/commerce/family-offers/ratification",
                    required_params=[],
                    response_contract=(
                        "canonical_family_offer_ratification_projection_v1"
                    ),
                ),
                evidence_route="/operator/commerce/family-offers/ratification",
                render_schema={
                    "sections": [
                        {
                            "label": "Ratification summary",
                            "fields": [
                                "eligible_family_count",
                                "ratified_family_count",
                                "decision_required_count",
                                "create_new_count",
                                "clone_archived_count",
                                "ready_count",
                            ],
                        },
                        {
                            "label": "Canonical recommendation",
                            "fields": [
                                "family_rows.course_group_id",
                                "family_rows.family_name",
                                "family_rows.recommended_classification",
                                "family_rows.canonical_recommendation.action",
                                "family_rows.canonical_recommendation.special_offer_id",
                                "family_rows.canonical_recommendation.title",
                                "family_rows.canonical_recommendation.recommendation_basis",
                                "family_rows.missing_assets",
                                "family_rows.operator_decision_required",
                                "family_rows.decision_reason",
                            ],
                        },
                    ]
                },
                empty_state="Canonical Family Offer recommendations are not mounted.",
                disabled_reason=(
                    "Canonical Offer Ratification is read-only in Observatory."
                ),
            ),
            OperatorPanelDescriptor(
                panel_id="operator.canonical_family_offer.preparation_plan.plan",
                supported_workload_ids=[
                    "operator.canonical_family_offer.preparation_plan"
                ],
                panel_type="dry_run",
                label="Preparation Plan",
                display_order=40,
                required_modes=["dry_run"],
                required_capabilities=["dry_run_supported"],
                visibility_policy="disabled_when_unavailable",
                data_source=OperatorPanelDataSource(
                    kind="route",
                    method="GET",
                    route_template="/operator/commerce/family-offers/preparation-plan",
                    required_params=[],
                    response_contract=(
                        "canonical_family_offer_preparation_plan_projection_v1"
                    ),
                ),
                evidence_route="/operator/commerce/family-offers/preparation-plan",
                render_schema={
                    "sections": [
                        {
                            "label": "Plan summary",
                            "fields": [
                                "schema_version",
                                "generated_at",
                                "environment",
                                "plan_state",
                                "eligible_family_count",
                                "planned_family_count",
                                "blocked_family_count",
                                "total_action_count",
                                "mutation_free",
                                "execute_supported",
                            ],
                        },
                        {
                            "label": "Family plan",
                            "fields": [
                                "family_plans.course_group_id",
                                "family_plans.family_name",
                                "family_plans.inventory_status",
                                "family_plans.ratification_classification",
                                "family_plans.plan_status",
                                "family_plans.stop_reason",
                                "family_plans.ready_for_runtime",
                            ],
                        },
                    ]
                },
                empty_state="Canonical Family Offer preparation plan is not mounted.",
                disabled_reason=(
                    "Preparation Plan is a dry-run-only Commerce Operator workload."
                ),
            ),
            OperatorPanelDescriptor(
                panel_id="operator.canonical_family_offer.preparation_plan.dependency_graph",
                supported_workload_ids=[
                    "operator.canonical_family_offer.preparation_plan"
                ],
                panel_type="evidence",
                label="Dependency Graph",
                display_order=50,
                required_modes=["evidence"],
                required_capabilities=["evidence_supported"],
                visibility_policy="disabled_when_unavailable",
                data_source=OperatorPanelDataSource(
                    kind="route",
                    method="GET",
                    route_template="/operator/commerce/family-offers/preparation-plan",
                    required_params=[],
                    response_contract=(
                        "canonical_family_offer_preparation_plan_projection_v1"
                    ),
                ),
                evidence_route="/operator/commerce/family-offers/preparation-plan",
                render_schema={
                    "sections": [
                        {
                            "label": "Dependency graph",
                            "fields": [
                                "family_plans.family_name",
                                "family_plans.dependency_graph.nodes",
                                "family_plans.dependency_graph.edges",
                                "family_plans.dependency_graph.ready_for_runtime_depends_on",
                                "family_plans.dependency_graph.final_state",
                            ],
                        }
                    ]
                },
                empty_state="Preparation dependency graph is not mounted.",
                disabled_reason=(
                    "Dependency Graph is dry-run evidence only in Observatory."
                ),
            ),
            OperatorPanelDescriptor(
                panel_id="operator.canonical_family_offer.preparation_plan.required_actions",
                supported_workload_ids=[
                    "operator.canonical_family_offer.preparation_plan"
                ],
                panel_type="dry_run",
                label="Required Actions",
                display_order=60,
                required_modes=["dry_run"],
                required_capabilities=["dry_run_supported"],
                visibility_policy="disabled_when_unavailable",
                data_source=OperatorPanelDataSource(
                    kind="route",
                    method="GET",
                    route_template="/operator/commerce/family-offers/preparation-plan",
                    required_params=[],
                    response_contract=(
                        "canonical_family_offer_preparation_plan_projection_v1"
                    ),
                ),
                evidence_route="/operator/commerce/family-offers/preparation-plan",
                render_schema={
                    "sections": [
                        {
                            "label": "Required actions",
                            "fields": [
                                "family_plans.family_name",
                                "family_plans.required_actions.action_id",
                                "family_plans.required_actions.action_type",
                                "family_plans.required_actions.sequence",
                                "family_plans.required_actions.reason",
                                "family_plans.required_actions.authority_owner",
                                "family_plans.required_actions.dependencies",
                                "family_plans.required_actions.expected_result",
                                "family_plans.required_actions.mutation_scope",
                                "family_plans.required_actions.source_archived_special_offer_id",
                                "family_plans.required_actions.expected_new_special_offer_placeholder",
                                "family_plans.required_actions.downstream_dependency_ids",
                            ],
                        }
                    ]
                },
                empty_state="Preparation actions are not mounted.",
                disabled_reason=(
                    "Required Actions are dry-run evidence only in Observatory."
                ),
            ),
            OperatorPanelDescriptor(
                panel_id="operator.canonical_family_offer.preparation_plan.dry_run",
                supported_workload_ids=[
                    "operator.canonical_family_offer.preparation_plan"
                ],
                panel_type="dry_run",
                label="Dry Run",
                display_order=70,
                required_modes=["dry_run"],
                required_capabilities=["dry_run_supported"],
                visibility_policy="disabled_when_unavailable",
                data_source=OperatorPanelDataSource(
                    kind="route",
                    method="GET",
                    route_template="/operator/commerce/family-offers/preparation-plan",
                    required_params=[],
                    response_contract=(
                        "canonical_family_offer_preparation_plan_projection_v1"
                    ),
                ),
                evidence_route="/operator/commerce/family-offers/preparation-plan",
                render_schema={
                    "sections": [
                        {
                            "label": "Dry-run safety",
                            "fields": [
                                "authority_note",
                                "mutation_free",
                                "execute_supported",
                                "allowed_actions",
                                "policy.discount_percent",
                                "policy.binding_creation_policy",
                                "policy.content_generation_policy",
                            ],
                        }
                    ]
                },
                empty_state="Preparation dry-run evidence is not mounted.",
                disabled_reason=(
                    "Dry Run is evidence only; execute is not mounted."
                ),
            ),
        ]
    )


def build_canonical_admin_view(flow_id: str) -> CanonicalAdminView:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(build_canonical_admin_view_async(flow_id))
    raise RuntimeError(
        "build_canonical_admin_view_async must be awaited inside an active event loop"
    )


async def build_canonical_admin_view_async(flow_id: str) -> CanonicalAdminView:
    normalized_flow_id = normalize_flow_id(flow_id)

    from . import decision_intelligence
    from .app_review_audit_store import get_default_audit_event_store
    from .app_review_explanation import AppReviewExplanationEngine
    from .app_review_preflight import AppReviewPreFlightEngine
    from .app_review_policy_versioning import get_active_policy_version

    replay = decision_intelligence.replay_flow(normalized_flow_id)
    explanation = AppReviewExplanationEngine().build_explanation(normalized_flow_id)
    preflight = AppReviewPreFlightEngine().run_preflight(flow_id=normalized_flow_id)
    active_policy_version = get_active_policy_version()
    audit_event_count = len(
        get_default_audit_event_store().list_by_flow_id(normalized_flow_id)
    )

    user_id = _user_id_from_existing_projection(replay)
    media_id, lesson_id = _media_identifiers_from_existing_projection(replay)
    environment = explanation.identity.environment or _optional_text(
        replay.get("environment")
    )
    registry = ProjectionMappingLayer().resolve(
        normalized_flow_id,
        user_id=user_id,
        media_id=media_id,
        lesson_id=lesson_id,
    )
    domain_surface = await _domain_surface(
        user_id=user_id,
        media_id=media_id,
        lesson_id=lesson_id,
        registry=registry,
    )

    return CanonicalAdminView(
        identity=CanonicalAdminIdentity(
            flow_id=normalized_flow_id,
            user_id=user_id,
            environment=environment,
        ),
        registry=registry,
        state_summary=CanonicalAdminStateSummary(
            lifecycle_state=_first_text(
                explanation.decision_reason_class,
                *(preflight.reason_codes or []),
            ),
            system_health_state=preflight.policy_result.status,
            risk_state=_risk_state_from_existing_preflight(preflight),
        ),
        projection_references=_projection_references(registry),
        aggregated_insights=CanonicalAdminAggregatedInsights(
            primary_failure_domain=(
                explanation.apple_verification_breakdown.failure_cluster
            ),
            routing_summary=_routing_summary_from_explanation(explanation),
            apple_verification_summary=_apple_summary_from_explanation(explanation),
            payment_summary=_payment_summary_from_explanation(explanation),
        ),
        policy_surface=_policy_surface_from_preflight(
            preflight,
            active_policy_version=active_policy_version,
        ),
        replay_surface=_replay_surface_from_existing_replay(replay),
        explanation_surface=_explanation_surface_from_explanation(explanation),
        domain_surface=domain_surface,
        observability_metadata=CanonicalAdminObservabilityMetadata(
            event_count=audit_event_count,
            replay_available=bool(int(replay.get("event_count") or 0)),
            cache_hit_status={
                "preflight": preflight.cache_hit,
                "policy": preflight.policy_result.cache_hit,
                "explanation": None,
            },
        ),
        drift_context=CanonicalAdminDriftContext(
            policy_drift_state=(
                preflight.drift_risk_assessment.model_dump(mode="json")
                if preflight.drift_risk_assessment is not None
                else None
            ),
            explanation_drift_state=None,
        ),
        ui_hints=CanonicalAdminUiHints(
            severity_level=_severity_from_existing_preflight(preflight),
            recommended_view_mode=_view_mode_from_existing_outputs(
                preflight=preflight,
                replay=replay,
            ),
        ),
    )


def normalize_flow_id(flow_id: str) -> str:
    normalized = str(flow_id or "").strip()
    if not normalized:
        raise ValueError("flow_id must be non-empty")
    if len(normalized) > 128:
        raise ValueError("flow_id must be 128 characters or fewer")
    return normalized


def _reference(
    *,
    projection_key: str,
    owner: str,
    reference_kind: ReferenceKind,
    module_path: str,
    symbol: str,
    route_path: str | None,
    lookup: Mapping[str, str | None],
    unresolved_reason: str | None = None,
    suggested_next_tool: str | None = None,
) -> CanonicalProjectionReference:
    return CanonicalProjectionReference(
        projection_key=projection_key,
        owner=owner,
        reference_kind=reference_kind,
        module_path=module_path,
        symbol=symbol,
        route_path=route_path,
        lookup=dict(lookup),
        unresolved_reason=unresolved_reason,
        suggested_next_tool=suggested_next_tool,
    )


def _projection_references(
    registry: CanonicalObservabilityRegistry,
) -> CanonicalProjectionReferences:
    return CanonicalProjectionReferences(
        entry_state_ref=registry.entry_state_projection_ref,
        flow_explanation_ref=registry.flow_explanation_projection_ref,
        policy_preflight_ref=registry.policy_preflight_projection_ref,
        counterfactual_ref=registry.counterfactual_projection_ref,
        user_domain_ref=registry.user_domain_projection_ref,
        media_ref=registry.media_projection_ref,
        payment_ref=registry.payment_projection_ref,
    )


def _routing_summary_from_explanation(explanation: Any) -> dict[str, Any]:
    route_chain = explanation.router_decision_chain
    final_trace = route_chain[-1] if route_chain else None
    return {
        "source": "AppReviewRouteDecisionTrace",
        "trace_count": len(route_chain),
        "final_route": explanation.final_route,
        "decision_reason_class": explanation.decision_reason_class,
        "decision_path": final_trace.decision_path if final_trace else [],
    }


def _apple_summary_from_explanation(explanation: Any) -> dict[str, Any]:
    apple = explanation.apple_verification_breakdown
    return {
        "source": "AppReviewAppleVerificationBreakdown",
        "final_verification_status": apple.final_verification_status,
        "failure_cluster": apple.failure_cluster,
        "failure_reason_class": apple.failure_reason_class,
        "stage_count": len(apple.stage_timeline),
        "stages": [event.stage for event in apple.stage_timeline],
    }


def _payment_summary_from_explanation(explanation: Any) -> dict[str, Any]:
    settlement = explanation.settlement_outcome
    storekit = explanation.storekit_lifecycle_summary
    return {
        "source": "AppReview settlement and StoreKit summaries",
        "product_id": storekit.product_id,
        "verify_requested": storekit.verify_requested,
        "settled": settlement.settled,
        "membership_activated": settlement.membership_activated,
        "settlement_event_id": settlement.settlement_event_id,
    }


def _policy_surface_from_preflight(
    preflight: Any,
    *,
    active_policy_version: Any,
) -> CanonicalAdminPolicySurface:
    policy_result = preflight.policy_result
    return CanonicalAdminPolicySurface(
        policy_version_used=_optional_text(preflight.policy_version_used),
        active_policy_version_id=_optional_text(
            active_policy_version.policy_version_id
        ),
        ruleset_hash=_optional_text(active_policy_version.ruleset_hash),
        description=_optional_text(active_policy_version.description),
        evaluation_context_hash=_optional_text(policy_result.evaluation_context_hash),
        evaluation_timestamp=_optional_text(policy_result.evaluation_timestamp),
        policy_status=_optional_text(policy_result.status),
        violations=[
            _safe_model_dump(violation) for violation in (preflight.violations or [])
        ],
        reason_codes=[
            reason
            for reason in (_optional_text(value) for value in preflight.reason_codes)
            if reason is not None
        ],
        recommendation=_optional_text(preflight.recommendation),
        cache_hit=preflight.cache_hit,
        drift_risk_assessment=(
            _safe_model_dump(preflight.drift_risk_assessment)
            if preflight.drift_risk_assessment is not None
            else None
        ),
    )


def _replay_surface_from_existing_replay(
    replay: Mapping[str, Any],
) -> CanonicalAdminReplaySurface:
    ordered_events = [
        dict(event)
        for event in replay.get("ordered_events") or []
        if isinstance(event, Mapping)
    ]
    grouped_by_stage = replay.get("grouped_by_stage")
    timeline = replay.get("reconstructed_timeline")
    event_count = _optional_int(replay.get("event_count")) or len(ordered_events)
    ordered_stage_names = _ordered_unique(
        _optional_text(event.get("stage")) or "UNSTAGED" for event in ordered_events
    )
    replay_sources = _ordered_unique(
        _optional_text(event.get("source")) or "unknown" for event in ordered_events
    )
    replay_stage_count = (
        len(grouped_by_stage)
        if isinstance(grouped_by_stage, Mapping)
        else len(ordered_stage_names)
    )
    missing_stage_reasons: list[str] = []
    if event_count <= 0:
        missing_stage_reasons.append("replay contains no ordered events")
    if not isinstance(timeline, Mapping):
        missing_stage_reasons.append("reconstructed_timeline not available")
    return CanonicalAdminReplaySurface(
        replay_event_count=event_count,
        replay_stage_count=replay_stage_count,
        replay_sources=replay_sources,
        ordered_stage_names=ordered_stage_names,
        timeline_available=isinstance(timeline, Mapping),
        missing_stage_reasons=missing_stage_reasons,
    )


def _explanation_surface_from_explanation(
    explanation: Any,
) -> CanonicalAdminExplanationSurface:
    return CanonicalAdminExplanationSurface(
        routing_decision_chain=[
            _safe_model_dump(trace) for trace in explanation.router_decision_chain
        ],
        storekit_lifecycle_summary=_safe_model_dump(
            explanation.storekit_lifecycle_summary
        ),
        apple_stage_timeline=[
            _safe_model_dump(event)
            for event in explanation.apple_verification_breakdown.stage_timeline
        ],
        settlement_outcome=_safe_model_dump(explanation.settlement_outcome),
    )


async def _domain_surface(
    *,
    user_id: str | None,
    media_id: str | None,
    lesson_id: str | None,
    registry: CanonicalObservabilityRegistry,
) -> CanonicalAdminDomainSurface:
    user_surface, media_surface = await asyncio.gather(
        _user_domain_surface(user_id, registry.user_domain_projection_ref),
        _media_domain_surface(media_id, lesson_id, registry.media_projection_ref),
    )
    return CanonicalAdminDomainSurface(
        user_domain=user_surface,
        media_domain=media_surface,
    )


async def _user_domain_surface(
    user_id: str | None,
    reference: CanonicalProjectionReference,
) -> CanonicalAdminUserDomainSurface:
    if not user_id:
        return CanonicalAdminUserDomainSurface(
            resolved=False,
            unresolved_reason=reference.unresolved_reason,
            suggested_next_tool=reference.suggested_next_tool,
        )
    try:
        from .domain_observability.user_inspection import inspect_user

        payload = await inspect_user(user_id)
    except Exception as exc:  # pragma: no cover - defensive projection isolation
        return CanonicalAdminUserDomainSurface(
            resolved=False,
            unresolved_reason=f"inspect_user failed: {exc.__class__.__name__}",
            suggested_next_tool=reference.suggested_next_tool,
        )

    state_summary = _mapping(payload.get("state_summary"))
    truth_sources = _mapping(payload.get("truth_sources"))
    profile = _mapping(truth_sources.get("profile"))
    app_entry = _mapping(truth_sources.get("app_entry"))
    courses = _mapping(truth_sources.get("courses"))
    return CanonicalAdminUserDomainSurface(
        resolved=True,
        suggested_next_tool=reference.suggested_next_tool,
        status=_optional_text(payload.get("status")),
        auth_state_summary=_safe_model_dump(
            {
                "auth_user_state": state_summary.get("auth_user_state"),
                "email_verification_state": state_summary.get(
                    "email_verification_state"
                ),
                "auth_subject_state": state_summary.get("auth_subject_state"),
                "role_state": state_summary.get("role_state"),
            }
        ),
        onboarding_state=_first_text(
            state_summary.get("derived_onboarding_state"),
            state_summary.get("stored_onboarding_state"),
        ),
        profile_present=_optional_bool(profile.get("profile_present"))
        or state_summary.get("profile_state") == "present",
        membership_truth_source=_optional_text(app_entry.get("authority")),
        course_truth_available=bool(
            courses.get("authored_course_ids") is not None
            or courses.get("enrolled_course_ids") is not None
            or state_summary.get("authored_course_count") is not None
            or state_summary.get("enrolled_course_count") is not None
        ),
        inconsistencies=[
            _safe_model_dump(item)
            for item in payload.get("inconsistencies") or []
            if isinstance(item, Mapping)
        ],
    )


async def _media_domain_surface(
    media_id: str | None,
    lesson_id: str | None,
    reference: CanonicalProjectionReference,
) -> CanonicalAdminMediaDomainSurface:
    if not media_id and not lesson_id:
        return CanonicalAdminMediaDomainSurface(
            resolved=False,
            unresolved_reason=reference.unresolved_reason,
            suggested_next_tool=reference.suggested_next_tool,
        )
    try:
        from .domain_observability.media_inspection import inspect_media

        payload = await inspect_media(asset_id=media_id, lesson_id=lesson_id)
    except Exception as exc:  # pragma: no cover - defensive projection isolation
        return CanonicalAdminMediaDomainSurface(
            resolved=False,
            unresolved_reason=f"inspect_media failed: {exc.__class__.__name__}",
            suggested_next_tool=reference.suggested_next_tool,
        )

    state_summary = _mapping(payload.get("state_summary"))
    inconsistencies = [
        _safe_model_dump(item)
        for item in payload.get("inconsistencies") or []
        if isinstance(item, Mapping)
    ]
    recent_failure_count = _optional_int(state_summary.get("recent_failure_count")) or 0
    return CanonicalAdminMediaDomainSurface(
        resolved=True,
        suggested_next_tool=reference.suggested_next_tool,
        status=_optional_text(payload.get("status")),
        safe_media_health_summary=_safe_model_dump(
            {
                "control_plane_state": state_summary.get("control_plane_state"),
                "asset_count": state_summary.get("asset_count"),
                "lesson_media_count": state_summary.get("lesson_media_count"),
                "runtime_media_count": state_summary.get("runtime_media_count"),
                "recent_failure_count": recent_failure_count,
                "worker_status": state_summary.get("worker_status"),
            }
        ),
        runtime_projection_status=_runtime_projection_status(state_summary),
        worker_media_issue_count=recent_failure_count + len(inconsistencies),
        inconsistencies=inconsistencies,
    )


def _risk_state_from_existing_preflight(preflight: Any) -> str | None:
    drift = preflight.drift_risk_assessment
    if drift is not None:
        return drift.severity
    return preflight.policy_result.status


def _severity_from_existing_preflight(preflight: Any) -> str:
    drift = preflight.drift_risk_assessment
    if drift is not None:
        return drift.severity
    if preflight.violations:
        return str(preflight.violations[0].severity)
    status = str(preflight.policy_result.status)
    return "LOW" if status == "PASS" else "MEDIUM"


def _view_mode_from_existing_outputs(
    *, preflight: Any, replay: Mapping[str, Any]
) -> str:
    if preflight.violations:
        return "policy"
    if int(replay.get("event_count") or 0) > 0:
        return "timeline"
    return "overview"


def _user_id_from_existing_projection(replay: Mapping[str, Any]) -> str | None:
    for event in replay.get("ordered_events") or []:
        if not isinstance(event, Mapping):
            continue
        fields = event.get("fields")
        if isinstance(fields, Mapping):
            user_id = _optional_text(fields.get("user_id"))
            if user_id:
                return user_id
    return None


def _media_identifiers_from_existing_projection(
    replay: Mapping[str, Any],
) -> tuple[str | None, str | None]:
    media_id: str | None = None
    lesson_id: str | None = None
    for event in replay.get("ordered_events") or []:
        if not isinstance(event, Mapping):
            continue
        fields = event.get("fields")
        if not isinstance(fields, Mapping):
            continue
        media_id = media_id or _optional_text(fields.get("media_id"))
        media_id = media_id or _optional_text(fields.get("asset_id"))
        lesson_id = lesson_id or _optional_text(fields.get("lesson_id"))
        if media_id or lesson_id:
            return media_id, lesson_id
    return media_id, lesson_id


def _runtime_projection_status(state_summary: Mapping[str, Any]) -> str | None:
    runtime_count = _optional_int(state_summary.get("runtime_media_count"))
    if runtime_count is None:
        return _optional_text(state_summary.get("control_plane_state"))
    return "present" if runtime_count > 0 else "missing"


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _safe_model_dump(value: Any) -> dict[str, Any]:
    if hasattr(value, "model_dump"):
        raw = value.model_dump(mode="json")
    elif isinstance(value, Mapping):
        raw = dict(value)
    else:
        raw = {}
    redacted = _redact_sensitive(raw)
    return dict(redacted) if isinstance(redacted, Mapping) else {}


def _redact_sensitive(value: Any) -> Any:
    if isinstance(value, Mapping):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            if _is_sensitive_key(key_text):
                redacted[key_text] = "[redacted]"
            else:
                redacted[key_text] = _redact_sensitive(item)
        return redacted
    if isinstance(value, list):
        return [_redact_sensitive(item) for item in value]
    return value


def _is_sensitive_key(key: str) -> bool:
    normalized = key.lower()
    sensitive_exact_keys = {
        "display_name",
        "email",
        "email_address",
        "first_name",
        "full_name",
        "last_name",
        "phone",
        "phone_number",
    }
    sensitive_fragments = (
        "authorization",
        "jws",
        "password",
        "raw",
        "receipt",
        "secret",
        "token",
    )
    return normalized in sensitive_exact_keys or any(
        fragment in normalized for fragment in sensitive_fragments
    )


def _ordered_unique(values: Any) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        normalized = _optional_text(value)
        if normalized is None or normalized in seen:
            continue
        seen.add(normalized)
        ordered.append(normalized)
    return ordered


def _first_text(*values: str | None) -> str | None:
    for value in values:
        normalized = _optional_text(value)
        if normalized:
            return normalized
    return None


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _optional_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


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
    "CanonicalAdminView",
    "CanonicalObservabilityRegistry",
    "CanonicalProjectionReference",
    "OperatorPanelDataSource",
    "OperatorPanelDescriptor",
    "OperatorPanelRegistry",
    "OperatorWorkloadDescriptor",
    "OperatorWorkloadRegistry",
    "ProjectionMappingLayer",
    "build_canonical_admin_view",
    "build_canonical_admin_view_async",
    "build_operator_panel_registry",
    "build_operator_workload_registry",
    "normalize_flow_id",
]
