from __future__ import annotations

from .beta_policy import (
    BetaPolicyDecisionValue,
    BetaRiskCategory,
    BetaRouteClassification,
    default_decision_for_risk,
)

BetaRouteKey = tuple[str, str]


def beta_route_key(method: str, route_template: str) -> BetaRouteKey:
    return (method.strip().upper(), route_template.strip())


PILOT_BETA_ROUTE_CLASSIFICATIONS: dict[BetaRouteKey, BetaRouteClassification] = {
    beta_route_key("GET", "/courses"): BetaRouteClassification(
        route_template="/courses",
        method="GET",
        route_group="course_public",
        contract_owner="contracts/course_public_surface_contract.md",
        auth_required=False,
        app_entry_required=False,
        risk_category=BetaRiskCategory.PUBLIC_READ,
        external_beta_decision=BetaPolicyDecisionValue.ALLOW_PUBLIC_READ,
        response_filter_required=False,
    ),
    beta_route_key("GET", "/courses/"): BetaRouteClassification(
        route_template="/courses/",
        method="GET",
        route_group="course_public",
        contract_owner="contracts/course_public_surface_contract.md",
        auth_required=False,
        app_entry_required=False,
        risk_category=BetaRiskCategory.PUBLIC_READ,
        external_beta_decision=BetaPolicyDecisionValue.ALLOW_PUBLIC_READ,
        response_filter_required=False,
    ),
    beta_route_key("PATCH", "/profiles/me"): BetaRouteClassification(
        route_template="/profiles/me",
        method="PATCH",
        route_group="profile",
        contract_owner="contracts/profile_projection_contract.md",
        auth_required=True,
        app_entry_required=False,
        risk_category=BetaRiskCategory.PROFILE_OR_ONBOARDING_WRITE,
        external_beta_decision=BetaPolicyDecisionValue.DENY_BETA_WRITE,
        response_filter_required=False,
    ),
    beta_route_key(
        "POST",
        "/api/billing/create-subscription",
    ): BetaRouteClassification(
        route_template="/api/billing/create-subscription",
        method="POST",
        route_group="commerce",
        contract_owner="contracts/commerce_membership_contract.md",
        auth_required=True,
        app_entry_required=False,
        risk_category=BetaRiskCategory.PURCHASE_OR_BILLING,
        external_beta_decision=BetaPolicyDecisionValue.DENY_BETA_PURCHASE,
        response_filter_required=False,
    ),
    beta_route_key(
        "POST",
        "/api/native-payments/prepare",
    ): BetaRouteClassification(
        route_template="/api/native-payments/prepare",
        method="POST",
        route_group="native_payment_prepare",
        contract_owner="contracts/provider_neutral_settlement_contract.md",
        auth_required=True,
        app_entry_required=False,
        risk_category=BetaRiskCategory.PURCHASE_OR_BILLING,
        external_beta_decision=BetaPolicyDecisionValue.DENY_BETA_PURCHASE,
        response_filter_required=False,
    ),
    beta_route_key(
        "POST",
        "/api/native-payments/apple/verify",
    ): BetaRouteClassification(
        route_template="/api/native-payments/apple/verify",
        method="POST",
        route_group="native_payment_verify",
        contract_owner="contracts/provider_neutral_settlement_contract.md",
        auth_required=True,
        app_entry_required=False,
        risk_category=BetaRiskCategory.PURCHASE_OR_BILLING,
        external_beta_decision=BetaPolicyDecisionValue.DENY_BETA_PURCHASE,
        response_filter_required=False,
    ),
    beta_route_key(
        "POST",
        "/api/native-payments/google/verify",
    ): BetaRouteClassification(
        route_template="/api/native-payments/google/verify",
        method="POST",
        route_group="native_payment_verify",
        contract_owner="contracts/provider_neutral_settlement_contract.md",
        auth_required=True,
        app_entry_required=False,
        risk_category=BetaRiskCategory.PURCHASE_OR_BILLING,
        external_beta_decision=BetaPolicyDecisionValue.DENY_BETA_PURCHASE,
        response_filter_required=False,
    ),
}


def lookup_beta_route_classification(
    method: str,
    route_template: str | None,
) -> BetaRouteClassification | None:
    if route_template is None:
        return None
    return PILOT_BETA_ROUTE_CLASSIFICATIONS.get(
        beta_route_key(method, route_template),
    )


def validate_beta_route_registry() -> None:
    for key, classification in PILOT_BETA_ROUTE_CLASSIFICATIONS.items():
        if beta_route_key(classification.method, classification.route_template) != key:
            raise ValueError("beta route registry key does not match classification")
        if not classification.route_group:
            raise ValueError("beta route classification missing route_group")
        if not classification.contract_owner:
            raise ValueError("beta route classification missing contract_owner")
        if classification.risk_category == BetaRiskCategory.UNKNOWN:
            raise ValueError("beta route classification risk_category is unknown")
        expected_decision = default_decision_for_risk(classification.risk_category)
        if classification.external_beta_decision != expected_decision:
            raise ValueError("beta route classification decision does not match risk")
